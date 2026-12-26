"""Модели каталога. Поля записи — ровно как в ТЗ:
{id, title, category, source_url, download_url, preview_url, os_target,
version, author, license, rating, added_at, source_status}.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

#: Вкладки каталога (категории контента).
CATEGORIES: tuple[str, ...] = ("themes", "taskbar", "icons", "cursors", "sounds", "wallpaper")

CATEGORY_RU: dict[str, str] = {
    "themes": "Темы",
    "taskbar": "Панель задач",
    "icons": "Иконки",
    "cursors": "Курсоры",
    "sounds": "Звуки",
    "wallpaper": "Обои",
}


@dataclass
class CatalogItem:
    """Карточка каталога."""

    title: str
    category: str
    source_url: str
    download_url: str = ""
    preview_url: str = ""
    description: str = ""  # краткое описание (расширение к ТЗ, пусто у старых записей)
    os_target: str = "unknown"  # авто-парсер: 1903/2004/21H1/21H2/22H2/unknown
    version: str = ""
    author: str = ""
    license: str = ""
    rating: float = 0.0
    source: str = ""  # имя краулера (github/wincustomize/...)
    source_status: str = "ok"  # ok | unavailable
    added_at: float = field(default_factory=time.time)
    id: int | None = None  # назначается SQLite при записи
