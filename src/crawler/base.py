"""Общий интерфейс краулеров: один класс на источник.

Парсинг вынесен в чистые функции `parse_*`, принимающие готовый HTML/JSON-текст:
это позволяет тестировать парсеры на fixture-файлах без сети (pytest).
"""
from __future__ import annotations

import abc

import httpx

from catalog.models import CatalogItem


class BaseCrawler(abc.ABC):
    """Базовый краулер источника."""

    #: Короткое имя источника (пишется в SQLite.source).
    name: str = "base"
    #: URL для availability-пинга.
    ping_url: str = "https://example.com"
    #: Категории, которые источник отдаёт.
    categories: tuple[str, ...] = ()

    @abc.abstractmethod
    async def fetch_items(self, client: httpx.AsyncClient) -> list[CatalogItem]:
        """Сходить в сеть и вернуть карточки. При недоступности — пустой список
        (решение о пропуске принимает availability-checker ДО вызова)."""

    def mark(self, item: CatalogItem) -> CatalogItem:
        """Проставить источник всем карточкам."""
        item.source = self.name
        return item
