"""7themes и русские форумы кастомизации (OSZone, ru-board) — парсинг разделов тем.

Вёрстка форумов различается и периодически меняется, поэтому парсер написан
«широкими» селекторами с обязательной деградацией в пустой список. Конкретные
URL разделов задаются пользователем в config (не хардкодим чужие разделы).

За одно обновление первые MAX_ENRICH_PER_REFRESH тем открываются целиком:
оттуда берутся описание, превью-картинка и ссылка на вложение-пакет.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

import httpx
from selectolax.lexbor import LexborHTMLParser

from assets import strings
from catalog.models import CatalogItem
from catalog.os_target import parse_os_target
from crawler import page_cache
from crawler.base import BaseCrawler

#: Сколько тем за одно обновление открываем ради описания и превью.
MAX_ENRICH_PER_REFRESH = 15

#: Ссылка на вложение темы: файл кастомизации или прямая download-ссылка форума.
_ATTACHMENT_LINK_RE = re.compile(
    r"(?:\.(?:zip|7z|theme|themepack|msstyles|cur|ani|wav|ip)(?:$|[?#])"
    r"|/download/|/attachment|/attachments/|/dl/|do=download"
    r"|module=attach|attach_id=)",
    re.IGNORECASE,
)

_USER_AGENT = {"User-Agent": f"Mozilla/5.0 {strings.USER_AGENT}"}


class ForumsCrawler(BaseCrawler):
    """Краулер списков тем форумов (IPB/phpBB/uCoz-подобная разметка)."""

    name = "forums"
    ping_url = "https://7themes.su"
    categories = ("themes", "icons", "cursors", "wallpaper")

    def __init__(self, section_urls: list[tuple[str, str]] | None = None) -> None:
        if section_urls is None:
            # Ленивый импорт, чтобы не закольцевать crawler <-> core.
            from core import config
            section_urls = [
                (s[0], s[1]) for s in config.load().sources.forum_sections if len(s) >= 2
            ]
        self._sections = section_urls or []

    async def fetch_items(self, client: httpx.AsyncClient) -> list[CatalogItem]:
        items: list[CatalogItem] = []
        for url, category in self._sections:
            try:
                r = await client.get(url, timeout=10, headers=_USER_AGENT)
                if r.status_code != 200:
                    continue
                items.extend(parse_topic_list(r.text, url, category))
            except httpx.HTTPError:
                continue
        await self._enrich(client, items)
        return [self.mark(i) for i in items]

    async def _enrich(self, client: httpx.AsyncClient, items: list[CatalogItem]) -> None:
        """Докачивает описание и превью со страниц тем (первые N за обновление)."""
        for it in items[:MAX_ENRICH_PER_REFRESH]:
            cached = page_cache.read(it.source_url)
            if cached is not None:
                _apply_topic(it, cached)
                if it.download_url:
                    continue  # страница уже разобрана раньше — сеть не нужна
            try:
                r = await client.get(it.source_url, timeout=10, headers=_USER_AGENT)
            except httpx.HTTPError:
                continue
            if r.status_code != 200:
                continue
            desc, preview = parse_topic_detail(r.text, it.source_url)
            attachment = parse_topic_attachment(r.text, it.source_url)
            fields = {
                "description": desc,
                "preview_url": preview,
                "download_url": attachment,
            }
            page_cache.write(it.source_url, fields)
            _apply_topic(it, fields)


def _apply_topic(item: CatalogItem, fields: dict[str, str]) -> None:
    """Перенести поля страницы темы в карточку (не перетирая известное)."""
    desc = fields.get("description", "")
    preview = fields.get("preview_url", "")
    attachment = fields.get("download_url", "")
    if desc and not item.description:
        item.description = desc
    if preview and not item.preview_url:
        item.preview_url = preview
    if attachment:
        item.download_url = attachment
    if item.os_target == "unknown":
        item.os_target = parse_os_target(item.title, desc)


def parse_topic_list(html: str, base_url: str, category: str) -> list[CatalogItem]:
    """Чистый парсер списка тем форума (fixture-тесты).

    Покрывает типовую IPB/phpBB-разметку; при изменённой вёрстке возвращает [].
    """
    tree = LexborHTMLParser(html or "")
    out: list[CatalogItem] = []
    seen: set[str] = set()
    selectors = (
        "li.ipsDataItem a.ipsDataItem_title",  # IPB 4.x
        "tr[class*=row] a.topictitle",         # phpBB
        "div.thread a",                        # vBulletin
        "a.threadLink",                        # uCoz (7themes)
    )
    for sel in selectors:
        for a in tree.css(sel):
            href = str(a.attributes.get("href", ""))
            title = a.text(strip=True)
            if not href or not title or href in seen:
                continue
            if not href.startswith("http"):
                href = base_url.rstrip("/") + "/" + href.lstrip("/")
            seen.add(href)
            out.append(
                CatalogItem(
                    title=title,
                    category=category,
                    source_url=href,
                    os_target=parse_os_target(title),
                )
            )
        if out:
            break  # первый сработавший селектор — чтобы не дублировать темы
    return out


def parse_topic_detail(html: str, base_url: str) -> tuple[str, str]:
    """Чистый парсер страницы темы: (описание, ссылка на превью).

    При незнакомой вёрстке возвращает ("", "") — деградация без ошибок.
    """
    tree = LexborHTMLParser(html or "")
    desc = ""
    for sel in (
        "div.eMessage",      # uCoz (7themes)
        "div.ipsContained",  # IPB 4.x
        "div.content",       # phpBB
        "div.postContent",   # прочие
    ):
        node = tree.css_first(sel)
        if node and node.text(strip=True):
            desc = node.text(strip=True)[:280]
            break
    preview = ""
    for img in tree.css("img"):
        src = str(img.attributes.get("src", ""))
        if not src:
            continue
        low = src.lower()
        if any(w in low for w in ("avatar", "smile", "icon", "logo", "banner")):
            continue  # мелочь и аватарки — не превью
        if not low.endswith((".jpg", ".jpeg", ".png", ".gif", ".webp")):
            continue
        if not src.startswith("http"):
            src = base_url.rstrip("/") + "/" + src.lstrip("/")
        preview = src
        break
    return desc, preview


def parse_topic_attachment(html: str, base_url: str) -> str:
    """Найти ссылку на вложение (файл пакета) на странице темы.

    Ссылка с «пакетным» расширением важнее общей ссылки на вложение (та может
    вести на страницу загрузки форума). При незнакомой вёрстке возвращает ""
    — честно деградирует, ничего не выдумывая.
    """
    tree = LexborHTMLParser(html or "")
    package_re = re.compile(
        r"\.(?:zip|7z|theme|themepack|msstyles|cur|ani|wav|ip)(?:$|[?#])", re.IGNORECASE
    )
    fallback = ""
    for a in tree.css("a[href]"):
        href = str(a.attributes.get("href", ""))
        if not href:
            continue
        absolute = _absolute_link(href, base_url)
        if package_re.search(href):
            return absolute
        if not fallback and _ATTACHMENT_LINK_RE.search(href):
            fallback = absolute
    return fallback


def _absolute_link(href: str, base_url: str) -> str:
    """Сделать относительную/протокол-независимую ссылку абсолютной."""
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("http"):
        return href
    return urljoin(base_url, href)
