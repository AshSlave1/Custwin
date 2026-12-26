"""Формат-парсеры: (каталог пакета, файлы, карточка) → (payload ядра, warnings).

Каждый парсер — чистая функция без сети и без WinAPI, поэтому тестируется
на временных каталогах в любой ОС.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from catalog.models import CatalogItem

#: Контракт парсера. payload пустым не бывает: нечего применять → PackageError.
Builder = Callable[[Path, list[Path], CatalogItem], tuple[dict[str, Any], list[str]]]

__all__ = ["Builder"]
