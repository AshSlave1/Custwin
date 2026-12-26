"""Темы: найти .theme (приоритет) или .msstyles.

- `.theme` → payload {"path": <abs>} — ядро применяет файл целиком (цвета, курсоры,
  звуки, обои из пакета).
- только `.msstyles` → payload {"path": <abs>, "is_msstyles": True}. Ядро применяет
  стиль через хук темы (`VeneerThemeHook`): хук должен быть установлен и загружен
  после перезагрузки, иначе — честная ошибка с инструкцией. Флаг поднимается уже
  здесь, чтобы вердикт совместимости и UI знали о стиле ДО применения.
- `.themepack`/`.deskthemepack` — это CAB-контейнеры, разбор не поддержан: честный
  warning, а не попытка «применить как есть».
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from catalog.models import CatalogItem

THEME_EXT = ".theme"
MSSTYLES_EXT = ".msstyles"
PACK_EXTS = frozenset({".themepack", ".deskthemepack"})


def _pick(files: list[Path], ext: str) -> list[Path]:
    """Кандидаты расширения, отсортированные по глубине вложенности, затем по имени."""
    found = [f for f in files if f.suffix.lower() == ext]
    found.sort(key=lambda p: (len(p.parts), str(p).lower()))
    return found


def build(source_dir: Path, files: list[Path], item: CatalogItem) -> tuple[dict[str, Any], list[str]]:
    """Выбрать файл темы из пакета."""
    warnings: list[str] = []

    themes = _pick(files, THEME_EXT)
    if themes:
        chosen = themes[0]
        if len(themes) > 1:
            warnings.append(
                f"в пакете {len(themes)} файлов .theme — применён «{chosen.name}» "
                "(первый по вложенности и алфавиту)"
            )
        return ({"path": str(chosen)}, warnings)

    msstyles = _pick(files, MSSTYLES_EXT)
    if msstyles:
        chosen = msstyles[0]
        warnings.append(
            "в пакете только .msstyles: стиль применится через хук темы Veneer — "
            "один раз установите хук (нужны права администратора) и перезагрузитесь "
            "(см. docs/THEMES.md)"
        )
        return ({"path": str(chosen), "is_msstyles": True}, warnings)

    packs = [f for f in files if f.suffix.lower() in PACK_EXTS]
    if packs:
        warnings.append(
            f"найден {packs[0].name} — это контейнер .themepack, разбор не поддержан; "
            "распакуйте его вручную и добавьте в каталог как набор файлов"
        )

    return ({}, warnings)
