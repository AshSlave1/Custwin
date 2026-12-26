"""DeviantArt — НЕСТАБИЛЬНЫЙ из РФ источник (история блокировок).

Пониженный приоритет (предпоследний), таймаут 5 с, 1 попытка, без агрессивных
ретраев (правило 4 — обход блокировок запрещён). При недоступности источник
помечается unavailable, вкладка показывает пояснение.
"""
from __future__ import annotations

import httpx
from selectolax.lexbor import LexborHTMLParser

from catalog.models import CatalogItem
from catalog.os_target import parse_os_target
from crawler.base import BaseCrawler

TIMEOUT_SEC = 5.0


class DeviantArtCrawler(BaseCrawler):
    """Краулер поиска DeviantArt (RSS-эндпоинт + HTML-фолбэк)."""

    name = "deviantart"
    ping_url = "https://www.deviantart.com"
    categories = ("themes", "cursors", "icons", "wallpaper")

    async def fetch_items(self, client: httpx.AsyncClient) -> list[CatalogItem]:
        queries = {
            "windows 10 theme": "themes",
            "windows 10 cursors": "cursors",
            "windows 10 icons": "icons",
        }
        items: list[CatalogItem] = []
        for q, category in queries.items():
            try:
                r = await client.get(
                    f"https://www.deviantart.com/search?q={q.replace(' ', '%20')}",
                    timeout=TIMEOUT_SEC,  # короткий таймаут по ТЗ
                    headers={"User-Agent": "Mozilla/5.0 CustMgr"},
                )
                if r.status_code != 200:
                    continue
                items.extend(parse_search_page(r.text, category))
            except httpx.HTTPError:
                continue  # недоступно — без ретраев
        return [self.mark(i) for i in items]


def parse_search_page(html: str, category: str) -> list[CatalogItem]:
    """Чистый парсер страницы поиска (fixture-тесты); устойчив к JS-рендеру без данных."""
    tree = LexborHTMLParser(html or "")
    out: list[CatalogItem] = []
    seen: set[str] = set()
    # DeviantArt рендерит карточки в data-атрибутах; без JS доступны ссылки на deviation.
    for a in tree.css("a[href*='/art/']"):
        href = str(a.attributes.get("href", ""))
        if not href or href in seen:
            continue
        seen.add(href)
        title = a.text(strip=True) or href.rsplit("/art/", 1)[-1].split("?")[0].replace("-", " ")
        author = ""
        parts = href.split("deviantart.com/")
        if len(parts) > 1 and "/art/" in parts[1]:
            author = parts[1].split("/art/")[0]
        out.append(
            CatalogItem(
                title=title,
                category=category,
                source_url=href,
                author=author,
                os_target=parse_os_target(title),
            )
        )
    return out
