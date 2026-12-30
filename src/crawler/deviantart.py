"""DeviantArt — НЕСТАБИЛЬНЫЙ из РФ источник (история блокировок).

Пониженный приоритет (предпоследний), таймаут 5 с, 1 попытка, без агрессивных
ретраев (правило 4 — обход блокировок запрещён). При недоступности источник
помечается unavailable, вкладка показывает пояснение.

Страница поиска даёт только ссылки на deviation; ссылка на скачивание файла
есть лишь на самой странице работы, поэтому первые MAX_ENRICH_PER_REFRESH
карточек за одно обновление обогащаются: открываем страницу deviation и
извлекаем download-ссылку, превью и описание. Без доступа к файлу карточка
остаётся без download_url (честно, не выдумываем ссылку).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import httpx
from selectolax.lexbor import LexborHTMLParser

from assets import strings
from catalog.models import CatalogItem
from catalog.os_target import parse_os_target
from crawler import page_cache
from crawler.base import BaseCrawler

TIMEOUT_SEC = 5.0

#: Сколько карточек за одно обновление открываем ради download-ссылки/превью.
MAX_ENRICH_PER_REFRESH = 10

#: Ссылка на скачивание файла с DeviantArt: сам CDN или /download/<id>/...
DOWNLOAD_HREF_RE = re.compile(
    r"(?:download\.deviantart\.com/|/download/\d+|/download/[^\"'?#]+)",
    re.IGNORECASE,
)

#: Пакетные расширения, которые считаем готовым файлом кастомизации.
PACKAGE_EXT_RE = re.compile(
    r"\.(zip|7z|theme|themepack|msstyles|cur|ani|wav|ip)(?:$|[?#])", re.IGNORECASE
)


class DeviantArtCrawler(BaseCrawler):
    """Краулер поиска DeviantArt (HTML поиска + обогащение страниц deviation)."""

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
                    headers={"User-Agent": f"Mozilla/5.0 {strings.USER_AGENT}"},
                )
                if r.status_code != 200:
                    continue
                items.extend(parse_search_page(r.text, category))
            except httpx.HTTPError:
                continue  # недоступно — без ретраев
        await self._enrich(client, items)
        return [self.mark(i) for i in items]

    async def _enrich(self, client: httpx.AsyncClient, items: list[CatalogItem]) -> None:
        """Докачивает download-ссылку, превью и описание со страниц работ."""
        for it in items[:MAX_ENRICH_PER_REFRESH]:
            if it.download_url:
                continue
            cached = page_cache.read(it.source_url)
            if cached is not None:
                _apply_detail(it, cached)
                if it.download_url:
                    continue  # страница уже разобрана раньше — сеть не нужна
            try:
                r = await client.get(
                    it.source_url,
                    timeout=TIMEOUT_SEC,
                    headers={"User-Agent": f"Mozilla/5.0 {strings.USER_AGENT}"},
                )
            except httpx.HTTPError:
                continue
            if r.status_code != 200:
                continue
            detail = parse_deviation_page(r.text, it.source_url)
            fields = {
                "download_url": detail.download_url,
                "preview_url": detail.preview_url,
                "description": detail.description,
            }
            page_cache.write(it.source_url, fields)
            _apply_detail(it, fields)


def _apply_detail(item: CatalogItem, fields: dict[str, str]) -> None:
    """Перенести поля страницы deviation в карточку (не перетирая известное)."""
    download = fields.get("download_url", "")
    preview = fields.get("preview_url", "")
    description = fields.get("description", "")
    if download:
        item.download_url = download
    if preview and not item.preview_url:
        item.preview_url = preview
    if description and not item.description:
        item.description = description
    if item.os_target == "unknown":
        item.os_target = parse_os_target(item.title, description)


@dataclass
class DeviationDetail:
    """Распарсенные поля страницы deviation."""

    download_url: str = ""
    preview_url: str = ""
    description: str = ""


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
        preview = ""
        img = a.css_first("img")
        if img is not None:
            src = str(img.attributes.get("src") or img.attributes.get("data-src") or "")
            if src:
                preview = src
        out.append(
            CatalogItem(
                title=title,
                category=category,
                source_url=href,
                preview_url=preview,
                author=author,
                os_target=parse_os_target(title),
            )
        )
    return out


def parse_deviation_page(html: str, base_url: str = "https://www.deviantart.com") -> DeviationDetail:
    """Чистый парсер страницы deviation: download-ссылка, превью, описание.

    При незнакомой вёрстке возвращает пустые поля — деградация без ошибок.
    """
    tree = LexborHTMLParser(html or "")
    download = ""
    for a in tree.css("a[href]"):
        href = str(a.attributes.get("href", ""))
        if not href:
            continue
        direct = PACKAGE_EXT_RE.search(href.split("?")[0])
        if direct or DOWNLOAD_HREF_RE.search(href):
            if href.startswith("//"):
                href = "https:" + href
            elif not href.startswith("http"):
                href = base_url.rstrip("/") + "/" + href.lstrip("/")
            download = href
            break
    description = ""
    for sel in ("div[class*='dev-description']", "div[class*='description']", "meta[name='description']"):
        node = tree.css_first(sel)
        if node is not None:
            if sel.startswith("meta"):
                content = str(node.attributes.get("content", ""))
                if content:
                    description = content[:280]
                    break
            elif node.text(strip=True):
                description = node.text(strip=True)[:280]
                break
    preview = ""
    for img in tree.css("img"):
        src = str(img.attributes.get("src") or img.attributes.get("data-src") or "")
        if not src:
            continue
        low = src.lower().split("?")[0]
        if any(w in low for w in ("avatar", "smile", "icon", "logo", "banner", "emoji")):
            continue
        if low.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
            preview = src
            break
    return DeviationDetail(download_url=download, preview_url=preview, description=description)
