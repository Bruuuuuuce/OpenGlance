from __future__ import annotations

import ctypes
import json
import locale
from pathlib import Path
from typing import Dict, List, Tuple

from .config import LOCALES_DIR

BUILTIN_LOCALE_NAMES: Dict[str, str] = {
    "zh_CN": "简体中文",
    "zh_TW": "繁體中文",
    "en_US": "English",
}

_TRADITIONAL_LCIDS = {
    0x0404,  # zh-TW
    0x0C04,  # zh-HK
    0x1404,  # zh-MO
}
_SIMPLIFIED_LCIDS = {
    0x0804,  # zh-CN
    0x1004,  # zh-SG
}

_selected_lang: str = "auto"
_effective_lang: str = "zh_CN"
_catalogs: Dict[str, Dict[str, str]] = {}
_locale_names: Dict[str, str] = dict(BUILTIN_LOCALE_NAMES)
_loaded: bool = False


def detect_system_language() -> str:
    """Detect Windows UI language -> 'zh_CN' | 'zh_TW' | 'en_US'."""
    try:
        lcid = int(ctypes.windll.kernel32.GetUserDefaultUILanguage())
        if lcid in _TRADITIONAL_LCIDS:
            return "zh_TW"
        if lcid in _SIMPLIFIED_LCIDS:
            return "zh_CN"
        if (lcid & 0xFF) == 0x04:  # primary Chinese sublanguage fallback
            return "zh_CN"
        return "en_US"
    except Exception:
        pass

    try:
        loc = (locale.getlocale()[0] or "").lower()
        if any(tag in loc for tag in ("zh_tw", "zh_hk", "zh_mo", "hant", "traditional")):
            return "zh_TW"
        if loc.startswith("zh") or "chinese" in loc:
            return "zh_CN"
    except Exception:
        pass
    return "en_US"


def reload_locales(locales_dir: Path = LOCALES_DIR) -> None:
    """Load all JSON translation tables from locales/ (auto-discovers community locales)."""
    global _loaded
    _catalogs.clear()
    _locale_names.clear()
    _locale_names.update(BUILTIN_LOCALE_NAMES)

    if locales_dir.is_dir():
        for fp in sorted(locales_dir.glob("*.json")):
            code = fp.stem
            try:
                raw = json.loads(fp.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    continue
                meta = raw.get("_meta")
                if isinstance(meta, dict) and meta.get("name"):
                    _locale_names[code] = str(meta["name"])
                entries = {
                    str(k): str(v)
                    for k, v in raw.items()
                    if k != "_meta" and isinstance(v, str)
                }
                _catalogs[code] = entries
            except Exception:
                continue
    _loaded = True


def _ensure_loaded() -> None:
    if not _loaded:
        reload_locales()


def available_locales() -> List[Tuple[str, str]]:
    """Return ordered list of (code, native_display_name) for UI selectors."""
    _ensure_loaded()
    ordered = ["zh_CN", "zh_TW", "en_US"]
    extras = sorted(c for c in _locale_names if c not in ordered)
    return [(c, _locale_names.get(c, c)) for c in ordered + extras]


def set_language(lang_code: str) -> str:
    """Set requested language ('auto' or locale code) and return effective locale code."""
    global _selected_lang, _effective_lang
    _ensure_loaded()
    code = str(lang_code or "auto").strip()
    if code != "auto" and code not in _locale_names and code not in BUILTIN_LOCALE_NAMES:
        code = "auto"
    _selected_lang = code
    _effective_lang = detect_system_language() if code == "auto" else code
    return _effective_lang


def get_selected_language() -> str:
    return _selected_lang


def get_effective_language() -> str:
    _ensure_loaded()
    return _effective_lang


def ui_font_family() -> str:
    lang = get_effective_language()
    if lang == "en_US":
        return "Segoe UI"
    if lang == "zh_TW":
        return "Microsoft JhengHei UI"
    return "Microsoft YaHei UI"


def t(key: str, **kwargs) -> str:
    """Translate Simplified-Chinese canonical key into active locale with optional .format(**kwargs)."""
    _ensure_loaded()
    lang = _effective_lang
    tmpl = _catalogs.get(lang, {}).get(key, key)
    if kwargs:
        try:
            return tmpl.format(**kwargs)
        except Exception:
            try:
                return key.format(**kwargs)
            except Exception:
                return tmpl
    return tmpl


def format_direction(raw_dir: str) -> str:
    """Translate direction code(s) ('left', 'right', 'behind', or legacy Chinese) into active language."""
    if not raw_dir:
        return t("正后方")
    parts = [p.strip() for p in raw_dir.split("/") if p.strip()]
    mapped = []
    for p in parts:
        low = p.lower()
        if low in ("left", "左侧", "左側"):
            lbl = t("左侧")
        elif low in ("right", "右侧", "右側"):
            lbl = t("右侧")
        elif low in ("behind", "正后方", "正後方", "后方", "後方"):
            lbl = t("正后方")
        else:
            lbl = t(p)
        if lbl not in mapped:
            mapped.append(lbl)
    return " / ".join(mapped) if mapped else t("正后方")


# Alias for modules where 't' is used as a local variable (e.g., ThemeTokens)
tr = t

# Initialize default locale on import
set_language("auto")
