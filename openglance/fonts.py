from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from PySide6 import QtGui

from .config import FONTS_DIR
from .i18n import get_effective_language


# Lightweight open-source SIL OFL 1.1 UI font optionally staged under assets/fonts/
# (pre-bundled in portable GitHub Releases; downloaded via scripts/download_fonts.py).
BUNDLED_FONT_FILES: Dict[str, Tuple[str, str]] = {
    "inter": ("Inter-VF.ttf", "Inter"),
}

# Preload both Simplified and Traditional Windows CJK Regular+Bold TTC collections once
# before any window is painted. Under Qt6's FreeType backend on Windows:
#   1) Registering TTCs mid-session can perturb Qt's global fallback cache.
#   2) Explicitly loading msyh.ttc/msyhbd.ttc and msjh.ttc/msjhbd.ttc exposes true Bold (700)
#      for primary face #0 ("Microsoft YaHei" and "Microsoft JhengHei").
_WINDOWS_CJK_TTC_ALL: Tuple[str, ...] = (
    "msyh.ttc",
    "msyhbd.ttc",
    "msjh.ttc",
    "msjhbd.ttc",
)

_ATTEMPTED_FILES: Set[Path] = set()
_LOADED_FAMILIES: Set[str] = set()


@dataclass(frozen=True)
class LocaleTypography:
    """Per-locale font stacks, weights, point sizes, and micro-typography tokens."""

    lang: str
    ui_families: Tuple[str, ...]
    mono_families: Tuple[str, ...]
    css_ui_family: str
    css_mono_family: str
    base_pt: float
    page_title_pt: float
    page_title_weight: int
    page_sub_pt: float
    card_title_pt: float
    card_title_weight: int
    card_sub_pt: float
    field_label_pt: float
    field_label_weight: int
    field_hint_pt: float
    nav_pt: float
    nav_weight: int
    nav_active_weight: int
    section_tag_pt: float
    section_tag_weight: int
    section_tag_spacing: str
    btn_pt: float
    btn_weight: int
    emphasis_weight: int
    uses_bundled_latin: bool
    uses_bundled_cjk: bool


def _css_font_list(families: Iterable[str]) -> str:
    return ", ".join(f'"{fam}"' for fam in families)


def _dedupe_families(families: Iterable[str]) -> Tuple[str, ...]:
    out: List[str] = []
    seen: Set[str] = set()
    for fam in families:
        key = fam.strip()
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return tuple(out)


def _system_font_families() -> Set[str]:
    if QtGui.QGuiApplication.instance() is None:
        return set()
    try:
        return set(QtGui.QFontDatabase.families())
    except Exception:
        return set()


def _register_font_file(path: Path) -> Tuple[str, ...]:
    if QtGui.QGuiApplication.instance() is None:
        return ()
    if path in _ATTEMPTED_FILES:
        return ()
    if not path.is_file():
        return ()
    _ATTEMPTED_FILES.add(path)
    try:
        fid = QtGui.QFontDatabase.addApplicationFont(str(path))
        if fid < 0:
            return ()
        fams = tuple(QtGui.QFontDatabase.applicationFontFamilies(fid))
        _LOADED_FAMILIES.update(fams)
        return fams
    except Exception:
        return ()


def ensure_locale_fonts(lang: Optional[str] = None, fonts_dir: Optional[Path] = None) -> Set[str]:
    """Pre-register bundled Inter and all Windows CJK Regular+Bold TTC pairs once.

    Loading all font faces upfront (never lazily mid-session) guarantees live language
    switching (zh_CN <-> zh_TW <-> en_US) is 100% deterministic with zero font-cache drift.
    """
    _ = lang
    base_dir = fonts_dir or FONTS_DIR
    if QtGui.QGuiApplication.instance() is None:
        return set(_LOADED_FAMILIES)

    for _key, (filename, _family) in BUNDLED_FONT_FILES.items():
        _register_font_file(base_dir / filename)

    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for ttc_name in _WINDOWS_CJK_TTC_ALL:
        _register_font_file(win_fonts / ttc_name)

    return set(_LOADED_FAMILIES)


def _has_family(name: str, installed: Set[str]) -> bool:
    return (name in _LOADED_FAMILIES) or (name in installed)


def get_locale_typography(lang: Optional[str] = None, fonts_dir: Optional[Path] = None) -> LocaleTypography:
    """Resolve tailored font stacks and typographic tokens for en_US, zh_CN, or zh_TW.

    Each locale uses its own distinct primary family ("Inter" for en_US, "Microsoft YaHei"
    for zh_CN, "Microsoft JhengHei" for zh_TW) so Qt6 FreeType's QFontEngineMulti fallback
    cache never cross-contaminates Chinese scripts across live language switches.
    """
    eff = (lang or get_effective_language()).strip() or "zh_CN"
    ensure_locale_fonts(eff, fonts_dir=fonts_dir)
    installed = _system_font_families()

    has_inter = _has_family("Inter", installed)
    has_segoe_var = _has_family("Segoe UI Variable Text", installed) or _has_family("Segoe UI Variable", installed)
    segoe_var = "Segoe UI Variable Text" if _has_family("Segoe UI Variable Text", installed) else "Segoe UI Variable"

    latin_head: List[str] = []
    if has_inter:
        latin_head.append("Inter")
    if has_segoe_var:
        latin_head.append(segoe_var)
    latin_head.append("Segoe UI")

    if eff == "en_US":
        ui_fams = _dedupe_families(latin_head + ["Microsoft YaHei", "Microsoft YaHei UI"])
        mono_fams = _dedupe_families(["Cascadia Mono", "Consolas"] + latin_head)
        return LocaleTypography(
            lang="en_US",
            ui_families=ui_fams,
            mono_families=mono_fams,
            css_ui_family=_css_font_list(ui_fams),
            css_mono_family=_css_font_list(mono_fams),
            base_pt=10.0,
            page_title_pt=17.5,
            page_title_weight=700,
            page_sub_pt=9.4,
            card_title_pt=11.5,
            card_title_weight=700,
            card_sub_pt=9.2,
            field_label_pt=10.0 if has_inter else 10.2,
            field_label_weight=500 if has_inter else 400,
            field_hint_pt=9.0 if has_inter else 9.2,
            nav_pt=10.0,
            nav_weight=500,
            nav_active_weight=700,
            section_tag_pt=8.4,
            section_tag_weight=700,
            section_tag_spacing="0.6px",
            btn_pt=9.5,
            btn_weight=500,
            emphasis_weight=600,
            uses_bundled_latin=has_inter,
            uses_bundled_cjk=False,
        )

    if eff == "zh_TW":
        # Distinct primary family "Microsoft JhengHei" prevents Qt6 FreeType fallback collision
        # with zh_CN and guarantees authentic Taiwan Traditional glyphs + true Bold (700).
        ui_fams = _dedupe_families(
            ["Microsoft JhengHei", "Microsoft JhengHei UI"]
            + (["Inter"] if has_inter else [])
            + ([segoe_var] if has_segoe_var else [])
            + ["Segoe UI"]
        )
        mono_fams = _dedupe_families(
            ["Cascadia Mono", "Consolas", "Microsoft JhengHei", "Microsoft JhengHei UI"]
        )
        return LocaleTypography(
            lang="zh_TW",
            ui_families=ui_fams,
            mono_families=mono_fams,
            css_ui_family=_css_font_list(ui_fams),
            css_mono_family=_css_font_list(mono_fams),
            base_pt=10.2,
            page_title_pt=17.2,
            page_title_weight=700,
            page_sub_pt=9.5,
            card_title_pt=11.5,
            card_title_weight=700,
            card_sub_pt=9.3,
            field_label_pt=10.2,
            field_label_weight=400,
            field_hint_pt=9.3,
            nav_pt=10.2,
            nav_weight=400,
            nav_active_weight=700,
            section_tag_pt=9.0,
            section_tag_weight=700,
            section_tag_spacing="0.4px",
            btn_pt=9.6,
            btn_weight=400,
            emphasis_weight=700,
            uses_bundled_latin=has_inter,
            uses_bundled_cjk=False,
        )

    # Default: zh_CN (Simplified Chinese)
    # Distinct primary family "Microsoft YaHei" ensures crisp plump strokes + true Bold (700)
    # with zero cross-contamination when cycling zh_CN <-> zh_TW <-> en_US.
    ui_fams = _dedupe_families(
        ["Microsoft YaHei", "Microsoft YaHei UI"]
        + (["Inter"] if has_inter else [])
        + ([segoe_var] if has_segoe_var else [])
        + ["Segoe UI"]
    )
    mono_fams = _dedupe_families(
        ["Cascadia Mono", "Consolas", "Microsoft YaHei", "Microsoft YaHei UI"]
    )
    return LocaleTypography(
        lang="zh_CN",
        ui_families=ui_fams,
        mono_families=mono_fams,
        css_ui_family=_css_font_list(ui_fams),
        css_mono_family=_css_font_list(mono_fams),
        base_pt=10.0,
        page_title_pt=17.2,
        page_title_weight=700,
        page_sub_pt=9.4,
        card_title_pt=11.4,
        card_title_weight=700,
        card_sub_pt=9.2,
        field_label_pt=10.0,
        field_label_weight=400,
        field_hint_pt=9.1,
        nav_pt=10.0,
        nav_weight=400,
        nav_active_weight=700,
        section_tag_pt=8.8,
        section_tag_weight=700,
        section_tag_spacing="0.4px",
        btn_pt=9.5,
        btn_weight=400,
        emphasis_weight=700,
        uses_bundled_latin=has_inter,
        uses_bundled_cjk=False,
    )


def make_ui_font(
    pt: float = 10.0,
    weight: int = 400,
    *,
    mono: bool = False,
    lang: Optional[str] = None,
) -> QtGui.QFont:
    """Create a FreeType/DirectWrite-friendly, multi-family QFont tuned for the active locale."""
    typo = get_locale_typography(lang)
    font = QtGui.QFont()
    font.setFamilies(list(typo.mono_families if mono else typo.ui_families))
    font.setPointSizeF(float(pt))
    font.setWeight(QtGui.QFont.Weight(int(weight)))
    # PreferNoHinting + NoSubpixelAntialias pairs with Qt6's FreeType backend on Windows for
    # Chromium/macOS-grade smooth grayscale anti-aliasing and perfectly uniform CJK character
    # spacing across standard 1080p (100%) and fractional HiDPI (125% / 150% / 175% / 200%) displays.
    font.setHintingPreference(QtGui.QFont.HintingPreference.PreferNoHinting)
    font.setStyleStrategy(
        QtGui.QFont.StyleStrategy(
            QtGui.QFont.StyleStrategy.PreferAntialias
            | QtGui.QFont.StyleStrategy.NoSubpixelAntialias
        )
    )
    return font


def reset_font_cache_for_tests() -> None:
    """Clear module font-registration cache (used by unit tests simulating missing fonts)."""
    _ATTEMPTED_FILES.clear()
    _LOADED_FAMILIES.clear()
