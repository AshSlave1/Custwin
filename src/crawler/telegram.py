"""Telegram — публичные каналы через веб-превью https://t.me/s/<канал>.

Без Telegram API и без авторизации: только публичный HTML-превью, парсинг
selectolax'ом. Имена каналов — из настроек пользователя (не хардкодим).
"""
from __future__ import annotations

import re

import httpx
from selectolax.lexbor import LexborHTMLParser

from assets import strings
from catalog.models import CatalogItem
from catalog.os_target import parse_os_target
from crawler.base import BaseCrawler

ATTACHMENT_RE = re.compile(r"\.(zip|7z|theme|msstyles|themepack|cur|ani|wav|ip)$", re.IGNORECASE)

EXT_CATEGORY: dict[str, str] = {
    "zip": "themes", "7z": "themes", "theme": "themes", "themepack": "themes",
    "msstyles": "themes", "cur": "cursors", "ani": "cursors", "wav": "sounds", "ip": "icons",
}

#: Ключевые слова в имени архива, уточняющие категорию (по умолчанию zip → themes).
_ARCHIVE_HINTS: tuple[tuple[str, str], ...] = (
    ("cursor", "cursors"), ("sound", "sounds"), ("icon", "icons"),
    ("wallpaper", "wallpaper"), ("taskbar", "taskbar"),
)


class TelegramCrawler(BaseCrawler):
    """Краулер веб-превью публичных Telegram-каналов."""

    name = "telegram"
    ping_url = "https://t.me/s/windows_customization"
    categories = ("themes", "cursors", "sounds", "icons")

    def __init__(self, channels: list[str] | None = None) -> None:
        self._channels = channels or []

    async def fetch_items(self, client: httpx.AsyncClient) -> list[CatalogItem]:
        items: list[CatalogItem] = []
        for ch in self._channels:
            try:
                r = await client.get(
                    f"https://t.me/s/{ch}",
                    timeout=10,
                    headers={"User-Agent": f"Mozilla/5.0 {strings.USER_AGENT}"},
                )
                if r.status_code != 200:
                    continue
                items.extend(parse_channel_page(r.text, ch))
            except httpx.HTTPError:
                continue
        return [self.mark(i) for i in items]


def parse_channel_page(html: str, channel: str) -> list[CatalogItem]:
    """Чистый парсер страницы t.me/s/<channel> (fixture-тесты).

    Устойчив к пустой странице и сообщениям без вложений.
    """
    tree = LexborHTMLParser(html or "")
    out: list[CatalogItem] = []
    seen: set[str] = set()
    for msg in tree.css("div.tgme_widget_message_wrap, div.tgme_widget_message"):
        text_node = msg.css_first("div.tgme_widget_message_text")
        text = text_node.text(strip=True) if text_node else ""
        for a in msg.css("a[href]"):
            href = str(a.attributes.get("href", ""))
            m = ATTACHMENT_RE.search(href.split("?")[0])
            if not m or href in seen:
                continue
            ext = m.group(1).lower()
            seen.add(href)
            category = EXT_CATEGORY.get(ext, "themes")
            if ext in ("zip", "7z"):
                fname = href.split("?")[0].rsplit("/", 1)[-1].lower()
                category = next((c for key, c in _ARCHIVE_HINTS if key in fname), category)
            out.append(
                CatalogItem(
                    title=text[:80] or href.rsplit("/", 1)[-1],
                    category=category,
                    source_url=f"https://t.me/{channel}",
                    download_url=href,
                    os_target=parse_os_target(text),
                    author=channel,
                )
            )
    return out
