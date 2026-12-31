from __future__ import annotations

import os
import platform
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import List, Tuple

try:
    import winreg
except Exception:  # pragma: no cover - non-Windows fallback
    winreg = None  # type: ignore[assignment]

from . import __app_name__, __version__
from .config import APP_DIR, CRASH_LOG_PATH, DATA_DIR, MODELS_DIR
from .i18n import t

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE_NAME = "OpenGlance"
REQUIRED_MODEL_FILES = ("face_detection_yunet_2023mar.onnx",)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_autostart_command() -> str:
    """Build the command registered under HKCU Run for silent tray startup."""
    if is_frozen():
        return f'"{Path(sys.executable).resolve()}" --minimized'

    main_py = (APP_DIR / "main.py").resolve()
    venv_pyw = APP_DIR / ".venv" / "Scripts" / "pythonw.exe"
    if venv_pyw.is_file():
        pyw = venv_pyw.resolve()
    else:
        exe = Path(sys.executable).resolve()
        sib_pyw = exe.with_name("pythonw.exe")
        pyw = sib_pyw if sib_pyw.is_file() else exe
    return f'"{pyw}" "{main_py}" --minimized'


def is_autostart_enabled() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, AUTOSTART_VALUE_NAME)
            return bool(str(val or "").strip())
    except FileNotFoundError:
        return False
    except Exception:
        return False


def set_autostart(enabled: bool) -> Tuple[bool, str]:
    """Enable or disable per-user Windows login autostart (no UAC required)."""
    if winreg is None:
        return False, t("当前系统不支持 Windows 注册表自启动")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                cmd = get_autostart_command()
                winreg.SetValueEx(key, AUTOSTART_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                return True, t("已开启开机自启动（登录后自动静默运行于托盘）")
            try:
                winreg.DeleteValue(key, AUTOSTART_VALUE_NAME)
            except FileNotFoundError:
                pass
            return True, t("已关闭开机自启动")
    except Exception as e:
        return False, t("更新开机自启动失败：{err}", err=e)


def open_camera_privacy_settings() -> bool:
    """Open Windows Camera Privacy settings page directly."""
    try:
        os.startfile("ms-settings:privacy-webcam")  # type: ignore[attr-defined]
        return True
    except Exception:
        return False


def open_folder(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        os.startfile(str(path))  # type: ignore[attr-defined]
        return True
    except Exception:
        return False


def check_required_models() -> List[str]:
    """Return list of missing mandatory ONNX model filenames."""
    missing: List[str] = []
    for name in REQUIRED_MODEL_FILES:
        p = MODELS_DIR / name
        if not p.is_file() or p.stat().st_size < 1024:
            missing.append(name)
    return missing


def log_crash(exc_type, exc_value, exc_tb, context: str = "unhandled") -> Path:
    """Append structured diagnostic crash report to data/crash.log."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    entry = (
        f"=== [{ts}] {__app_name__} v{__version__} ({context}) ===\n"
        f"OS: {platform.platform()} | Python: {platform.python_version()} | Frozen: {is_frozen()}\n"
        f"AppDir: {APP_DIR}\n"
        f"{tb_text}\n"
    )
    try:
        # Cap crash log around 256 KB so long-lived portable installs never bloat disk
        if CRASH_LOG_PATH.is_file() and CRASH_LOG_PATH.stat().st_size > 262144:
            tail = CRASH_LOG_PATH.read_text(encoding="utf-8", errors="replace")[-131072:]
            CRASH_LOG_PATH.write_text(tail + "\n" + entry, encoding="utf-8")
        else:
            with CRASH_LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(entry)
    except Exception:
        pass
    return CRASH_LOG_PATH
