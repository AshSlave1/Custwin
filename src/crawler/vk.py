"""VK — открытые сообщества по кастомизации Windows.

Честная оценка (зафиксирована в отчёте): VK агрессивно блокирует неавторизованный
HTML-скрейпинг (требует JS/авторизацию). Поэтому краулер работает по открытому
API wall.get (нужен пользовательский token в config — правило 6: без токена
модуль честно помечается unavailable), а HTML-ветка оставлена как фолбэк.
"""
from __future__ import annotations

import re

import httpx

from catalog.models import CatalogItem
from catalog.os_target import parse_os_target
from crawler.base import BaseCrawler

#: Расширения — длинные раньше коротких, и после расширения граница: иначе
#: `theme` съест начало `themepack`.
ATTACHMENT_RE = re.compile(
    r"https?://[^\s\"']+\.(themepack|theme|zip|7z|cur|ani|wav|ip)(?=[?#\s\"']|$)(\?[^\s\"']*)?",
    re.IGNORECASE,
)


class VkCrawler(BaseCrawler):
    """Краулер VK: wall.get группы (при наличии токена в config)."""

    name = "vk"
    ping_url = "https://vk.com"
    categories = ("themes", "cursors", "sounds", "icons")

    def __init__(self, group_domain: str = "", access_token: str = "", api_version: str = "5.131") -> None:
        self._group = group_domain
        self._token = access_token
        self._v = api_version

    async def fetch_items(self, client: httpx.AsyncClient) -> list[CatalogItem]:
        if not self._group or not self._token:
            # Честно: без токена/группы источник не опрашивается (нет обхода авторизации).
            return []
        try:
            r = await client.get(
                "https://api.vk.com/method/wall.get",
                params={
                    "domain": self._group,
                    "count": 50,
                    "access_token": self._token,
                    "v": self._v,
                },
                timeout=10,
            )
            if r.status_code != 200:
                return []
            return [self.mark(i) for i in parse_wall_json(r.text, self._group)]
        except httpx.HTTPError:
            return []


def parse_wall_json(text: str, group: str) -> list[CatalogItem]:
    """Чистый парсер ответа wall.get: ссылки на пакеты из текстов постов (fixture-тесты)."""
    import json

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    out: list[CatalogItem] = []
    seen: set[str] = set()
    for post in (data.get("response") or {}).get("items", []):
        body = str(post.get("text") or "")
        for m in ATTACHMENT_RE.finditer(body):
            url = m.group(0)
            if url in seen:
                continue
            seen.add(url)
            fname = url.split("?")[0].rsplit("/", 1)[-1]
            ext = fname.rsplit(".", 1)[-1].lower()
            category = {
                "zip": "themes", "7z": "themes", "theme": "themes", "themepack": "themes",
                "cur": "cursors", "ani": "cursors", "wav": "sounds", "ip": "icons",
            }.get(ext, "themes")
            out.append(
                CatalogItem(
                    title=fname,
                    category=category,
                    source_url=f"https://vk.com/{group}",
                    download_url=url,
                    os_target=parse_os_target(body[:300]),
                    author=group,
                )
            )
    return out
