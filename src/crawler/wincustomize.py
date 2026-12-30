"""WinCustomize (wincustomize.com) — галереи тем/иконок/курсоров. Доступен из РФ.

Селекторы — по публичной вёрстке галерей; парсер устойчив к отсутствию блоков
(изменённая вёрстка → пустой список, не падение).
"""
from __future__ import annotations

import httpx
from selectolax.lexbor import LexborHTMLParser

from assets import strings
from catalog.models import CatalogItem
from catalog.os_target import parse_os_target
from crawler.base import BaseCrawler

BASE = "https://www.wincustomize.com"

#: раздел → категория
SECTIONS: dict[str, str] = {
    "/explore/windows/10/themes": "themes",
    "/explore/windows/10/icon-packs": "icons",
    "/explore/windows/10/cursors": "cursors",
}


class WinCustomizeCrawler(BaseCrawler):
    """Краулер галерей WinCustomize."""

    name = "wincustomize"
    ping_url = BASE
    categories = ("themes", "icons", "cursors")

    async def fetch_items(self, client: httpx.AsyncClient) -> list[CatalogItem]:
        items: list[CatalogItem] = []
        for section, category in SECTIONS.items():
            try:
                r = await client.get(
                    BASE + section,
                    timeout=10,
                    headers={"User-Agent": f"Mozilla/5.0 {strings.USER_AGENT}"},
                )
                if r.status_code != 200:
                    continue
                items.extend(parse_gallery(r.text, category))
            except httpx.HTTPError:
                continue
        return [self.mark(i) for i in items]


def parse_gallery(html: str, category: str) -> list[CatalogItem]:
    """Чистый парсер страницы галереи (fixture-тесты).

    Устойчив к: пустой странице, отсутствию превью/автора/ссылок, дублям.
    """
    tree = LexborHTMLParser(html or "")
    out: list[CatalogItem] = []
    seen: set[str] = set()
    for node in tree.css("div.item, article.item, div.gallery-item"):
        a = node.css_first("a[href]")
        if a is None:
            continue
        href = str(a.attributes.get("href", ""))
        if not href or href in seen:
            continue
        url = href if href.startswith("http") else BASE + href
        title_node = node.css_first(".item-title, h3, h2, a")
        title = (title_node.text(strip=True) if title_node else "") or href.rsplit("/", 1)[-1]
        author_node = node.css_first(".item-author, .author")
        author = author_node.text(strip=True) if author_node else ""
        img = node.css_first("img[src]")
        preview = ""
        if img is not None:
            src = str(img.attributes.get("src", ""))
            preview = src if src.startswith("http") else (BASE + src if src else "")
        seen.add(href)
        out.append(
            CatalogItem(
                title=title,
                category=category,
                source_url=url,
                preview_url=preview,
                author=author,
                os_target=parse_os_target(title, node.text(strip=True)[:400]),
            )
        )
    return out
