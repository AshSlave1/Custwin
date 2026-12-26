"""Палитры интерфейса Veneer.

Один QSS-шаблон (`assets/qss/theme.qss`) с токенами вида `@TOKEN@`; конкретные
цвета даёт палитра × режим (light/dark). В индустрии это называют «дизайн-системой»:
варианты цвета меняются целиком, раскладка и правила остаются те же.

Палитры:
- neon     — тёмный «неон» в духе Zapret-Control, но мягче: без свечения,
             приглушённые панели, градиент розовый → тёплый коралл;
- aurora   — бирюза и индиго, спокойная холодная;
- ember    — янтарь и терракота, тёплая;
- graphite — нейтральный графит с синим акцентом (классика).
"""
from __future__ import annotations

from dataclasses import dataclass

from core.config import LEGACY_ACCENT

__all__ = [
    "LEGACY_ACCENT",
    "PALETTES",
    "PALETTE_ORDER",
    "DEFAULT_PALETTE",
    "Palette",
    "get",
    "mix",
    "tokens",
]


@dataclass(frozen=True)
class Palette:
    """Вариант оформления: метаданные + два набора базовых цветов."""

    key: str
    dark: dict[str, str]
    light: dict[str, str]
    accent_dark: str
    accent_light: str
    accent2_dark: str
    accent2_light: str


PALETTES: dict[str, Palette] = {
    "neon": Palette(
        key="neon",
        accent_dark="#FF4D8D",
        accent_light="#D92B72",
        accent2_dark="#FF9A62",
        accent2_light="#E8783C",
        dark={
            "bg": "#0E0A14",
            "bg_elev": "#0A0710",
            "surface": "#17111F",
            "surface_2": "#1F1829",
            "surface_3": "#281F35",
            "border": "#2A2036",
            "border_strong": "#3D2F4D",
            "text": "#E9E2EE",
            "text_strong": "#FFFFFF",
            "text_muted": "#A79AB3",
            "text_faint": "#6F627D",
            "accent_text": "#1A0A12",
            "success": "#58D68D",
            "warn": "#F2C879",
            "danger": "#FF6B7E",
        },
        light={
            "bg": "#F7F3FA",
            "bg_elev": "#FFFFFF",
            "surface": "#FFFFFF",
            "surface_2": "#F1ECF6",
            "surface_3": "#E8E0F1",
            "border": "#E4DBEE",
            "border_strong": "#D0C2E0",
            "text": "#2A2033",
            "text_strong": "#150E1C",
            "text_muted": "#7A6C88",
            "text_faint": "#A79AB3",
            "accent_text": "#FFFFFF",
            "success": "#1E8E4E",
            "warn": "#A06A0E",
            "danger": "#C8382C",
        },
    ),
    "aurora": Palette(
        key="aurora",
        accent_dark="#3FD0C9",
        accent_light="#0FA6A0",
        accent2_dark="#7C8CFF",
        accent2_light="#5667E8",
        dark={
            "bg": "#0A1014",
            "bg_elev": "#070C0F",
            "surface": "#111A20",
            "surface_2": "#18242C",
            "surface_3": "#20303A",
            "border": "#1F2E38",
            "border_strong": "#2E4452",
            "text": "#DDE9EE",
            "text_strong": "#F4FBFF",
            "text_muted": "#8FA6B3",
            "text_faint": "#5E7381",
            "accent_text": "#04191A",
            "success": "#58D68D",
            "warn": "#F2C879",
            "danger": "#FF6B7E",
        },
        light={
            "bg": "#F1F6F7",
            "bg_elev": "#FFFFFF",
            "surface": "#FFFFFF",
            "surface_2": "#E9F1F3",
            "surface_3": "#DEE9EC",
            "border": "#D6E3E7",
            "border_strong": "#B8CFD6",
            "text": "#1C2A31",
            "text_strong": "#0B161B",
            "text_muted": "#5D7480",
            "text_faint": "#8FA6B3",
            "accent_text": "#FFFFFF",
            "success": "#1E8E4E",
            "warn": "#A06A0E",
            "danger": "#C8382C",
        },
    ),
    "ember": Palette(
        key="ember",
        accent_dark="#F0A24B",
        accent_light="#C96A1B",
        accent2_dark="#E5674F",
        accent2_light="#D2472F",
        dark={
            "bg": "#14100C",
            "bg_elev": "#0F0B08",
            "surface": "#1D1711",
            "surface_2": "#26201A",
            "surface_3": "#302820",
            "border": "#332A21",
            "border_strong": "#4A3D30",
            "text": "#EFE7DC",
            "text_strong": "#FFF9F0",
            "text_muted": "#B3A594",
            "text_faint": "#7D7164",
            "accent_text": "#1F1206",
            "success": "#6FD08C",
            "warn": "#F2C879",
            "danger": "#FF6B7E",
        },
        light={
            "bg": "#FAF5EE",
            "bg_elev": "#FFFFFF",
            "surface": "#FFFFFF",
            "surface_2": "#F4EDE3",
            "surface_3": "#EBE1D3",
            "border": "#E7DCCC",
            "border_strong": "#D5C4AC",
            "text": "#33281C",
            "text_strong": "#1B140D",
            "text_muted": "#7F7263",
            "text_faint": "#A89C8D",
            "accent_text": "#FFFFFF",
            "success": "#1E8E4E",
            "warn": "#A06A0E",
            "danger": "#C8382C",
        },
    ),
    "graphite": Palette(
        key="graphite",
        accent_dark="#5B9DF9",
        accent_light="#2F72D6",
        accent2_dark="#7C6CF0",
        accent2_light="#6B5CE0",
        dark={
            "bg": "#14171C",
            "bg_elev": "#101317",
            "surface": "#1B2027",
            "surface_2": "#232A33",
            "surface_3": "#2C353F",
            "border": "#2A323C",
            "border_strong": "#3C4754",
            "text": "#E4E9EF",
            "text_strong": "#FFFFFF",
            "text_muted": "#98A4B2",
            "text_faint": "#65717F",
            "accent_text": "#07111F",
            "success": "#58D68D",
            "warn": "#F2C879",
            "danger": "#FF6B7E",
        },
        light={
            "bg": "#F3F5F8",
            "bg_elev": "#FFFFFF",
            "surface": "#FFFFFF",
            "surface_2": "#ECEFF4",
            "surface_3": "#E2E7EE",
            "border": "#DCE2EA",
            "border_strong": "#C2CCD8",
            "text": "#1F2732",
            "text_strong": "#0D1319",
            "text_muted": "#66737F",
            "text_faint": "#98A4B2",
            "accent_text": "#FFFFFF",
            "success": "#1E8E4E",
            "warn": "#A06A0E",
            "danger": "#C8382C",
        },
    ),
}

#: Порядок в переключателе палитр.
PALETTE_ORDER: tuple[str, ...] = ("neon", "aurora", "ember", "graphite")
DEFAULT_PALETTE = "neon"


def get(key: str | None) -> Palette:
    """Палитра по ключу; неизвестный ключ → палитра по умолчанию."""
    if key and key in PALETTES:
        return PALETTES[key]
    return PALETTES[DEFAULT_PALETTE]


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mix(a: str, b: str, t: float) -> str:
    """Смешать два hex-цвета: t=0 → a, t=1 → b."""
    ar, ag, ab = _rgb(a)
    br, bg, bb = _rgb(b)
    r = round(ar + (br - ar) * t)
    g = round(ag + (bg - ag) * t)
    bl = round(ab + (bb - ab) * t)
    return f"#{r:02X}{g:02X}{bl:02X}"


def tokens(key: str | None, mode: str, accent: str = "") -> dict[str, str]:
    """Все токены шаблона для палитры/режима с учётом пользовательского акцента.

    accent пустой (или старый дефолт #0078D7) → акцент берётся из палитры.
    """
    pal = get(key)
    dark = mode != "light"
    d = pal.dark if dark else pal.light
    user_accent = accent.strip() if accent else ""
    if user_accent == LEGACY_ACCENT:
        user_accent = ""
    base_accent = (pal.accent_dark if dark else pal.accent_light)
    if user_accent:
        base_accent = user_accent
        accent_2 = mix(base_accent, d["text_strong"], 0.18)
    else:
        accent_2 = pal.accent2_dark if dark else pal.accent2_light

    surface = d["surface"]
    border = d["border"]
    to_light = "#FFFFFF"
    to_dark = "#000000"
    # В тёмном режиме ховер «светлеет» к белому, в светлом — «темнеет» к чёрному.
    hover_mix = (to_light, 0.12) if dark else (to_dark, 0.08)
    press_mix = (to_light, 0.22) if dark else (to_dark, 0.16)

    out: dict[str, str] = {
        "BG": d["bg"],
        "BG_ELEV": d["bg_elev"],
        "SURFACE": surface,
        "SURFACE_2": d["surface_2"],
        "SURFACE_3": d["surface_3"],
        "BORDER": border,
        "BORDER_STRONG": d["border_strong"],
        "TEXT": d["text"],
        "TEXT_STRONG": d["text_strong"],
        "TEXT_MUTED": d["text_muted"],
        "TEXT_FAINT": d["text_faint"],
        "ACCENT": base_accent,
        "ACCENT_2": accent_2,
        "ACCENT_TEXT": d["accent_text"] if not user_accent else d["accent_text"],
        "ACCENT_SOFT": mix(base_accent, surface, 0.84),
        "ACCENT_SOFT_2": mix(accent_2, surface, 0.88),
        "ACCENT_BORDER": mix(base_accent, border, 0.50),
        "ACCENT_HOVER": mix(base_accent, hover_mix[0], hover_mix[1]),
        "ACCENT_PRESSED": mix(base_accent, press_mix[0], press_mix[1]),
        "ACCENT_2_HOVER": mix(accent_2, hover_mix[0], hover_mix[1]),
        "ACCENT_2_PRESSED": mix(accent_2, press_mix[0], press_mix[1]),
        "SUCCESS_FG": d["success"],
        "SUCCESS_BG": mix(d["success"], surface, 0.84),
        "SUCCESS_BORDER": mix(d["success"], surface, 0.66),
        "WARN_FG": d["warn"],
        "WARN_BG": mix(d["warn"], surface, 0.84),
        "WARN_BORDER": mix(d["warn"], surface, 0.66),
        "DANGER_FG": d["danger"],
        "DANGER_BG": mix(d["danger"], surface, 0.84),
        "DANGER_BORDER": mix(d["danger"], surface, 0.66),
        "DANGER_HOVER": mix(d["danger"], surface, 0.76),
    }
    return out
