"""Яндекс.Диск — публичные папки кастомизации через официальный Public API.

Ссылки на папки собираются автоматически: сборщик ходит по темам форума
7themes.su и выуживает оттуда адреса вида disk.yandex.ru / yadi.sk.
Найденные ссылки и список уже отсканированных тем сохраняются в файлы
рядом с программой, чтобы не сканировать одно и то же повторно.
Свои папки можно добавлять вручную в yandex_folders.txt (по одной на строку).

API: GET https://cloud-api.yandex.net/v1/disk/public/resources?public_key=<url>
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import re

import httpx

from catalog.models import CatalogItem
from catalog.os_target import parse_os_target
from core import config
from core.logger import get
from crawler.base import BaseCrawler

log = get(__name__)

API = "https://cloud-api.yandex.net/v1/disk/public/resources"

# Рабочие списки храним в %LOCALAPPDATA%\Veneer, а не в CWD процесса.
FOLDERS_FILE: pathlib.Path = config.BASE_DIR / "yandex_folders.txt"
SCAN_CACHE: pathlib.Path = config.BASE_DIR / "yandex_scanned.txt"

FORUM_PAGES = (
    "https://7themes.su/forum/22",
    "https://7themes.su/forum/24",
    "https://7themes.su/forum/7",
)

#: Ссылки на темы форума (формат uCoz: /forum/<раздел>-<тема>-<страница>).
_TOPIC_RE = re.compile(r'href="(/forum/\d+-\d+-\d+)"')
#: Ссылки на публичные папки и файлы Яндекса.
_YANDEX_RE = re.compile(
    r'https?://(?:disk\.yandex\.[a-z]{2,6}|yadi\.sk)/[^\s"\'<>]+', re.IGNORECASE
)

#: Сколько новых тем сканировать за одно обновление.
MAX_TOPICS_PER_REFRESH = 40
#: Максимум страниц одной темы, чтобы не застревать в гигантских темах.
MAX_PAGES_PER_TOPIC = 10

#: Соответствие расширений и категорий.
EXT_CATEGORY: dict[str, str] = {
    ".zip": "themes",  # содержимое уточнит downloader-валидация
    ".theme": "themes",
    ".themepack": "themes",
    ".msstyles": "themes",
    ".cur": "cursors",
    ".ani": "cursors",
    ".wav": "sounds",
    ".ip": "icons",
    ".jpg": "wallpaper",
    ".png": "wallpaper",
    ".jpeg": "wallpaper",
}


class YandexDiskCrawler(BaseCrawler):
    """Краулер публичных папок Яндекс.Диска."""

    name = "yandex_disk"
    ping_url = "https://cloud-api.yandex.net"
    categories = ("themes", "cursors", "sounds", "icons", "wallpaper")

    def __init__(self, public_folder_urls: list[str] | None = None) -> None:
        self._extra = public_folder_urls or []

    async def fetch_items(self, client: httpx.AsyncClient) -> list[CatalogItem]:
        folders = self._load_folders()
        folders.update(self._extra)
        folders.update(await self._discover_folders(client))
        self._save_folders(folders)
        log.info("[yandex] папок в списке: %d", len(folders))

        items: list[CatalogItem] = []
        for folder in sorted(folders):
            try:
                r = await client.get(API, params={"public_key": folder, "limit": 100}, timeout=10)
                if r.status_code != 200:
                    continue
                parsed = parse_public_folder(r.text, folder)
                # Ссылка ведёт на один файл → /download без path; на папку → path к файлу.
                is_file = _public_is_file(r.text)
                for it in parsed:
                    if not it.download_url:
                        name = None if is_file else it.title
                        it.download_url = await self._resolve_file_url(client, folder, name)
                items.extend(parsed)
            except httpx.HTTPError:
                continue
        return [self.mark(i) for i in items]

    @staticmethod
    async def _resolve_file_url(client: httpx.AsyncClient, folder: str, name: str | None) -> str:
        """Прямая ссылка на скачивание: файл из публичной папки (path) или сама
        публичная ссылка на файл (path=None). Не получилось — пусто (честно).

        Две попытки: первая может упасть на коротком сбое сети/CDN, вторая
        добирает. Зеркал у Яндекса нет — только его официальный Public API.
        """
        params: dict[str, str] = {"public_key": folder}
        if name:
            params["path"] = "/" + name.lstrip("/")
        for attempt in range(2):
            try:
                r = await client.get(f"{API}/download", params=params, timeout=10)
                if r.status_code == 200:
                    href = r.json().get("href")
                    if isinstance(href, str) and href.startswith("http"):
                        return href
                elif r.status_code < 500:
                    return ""
            except (httpx.HTTPError, ValueError):
                pass
            if attempt == 0:
                await asyncio.sleep(0.3)
        return ""

    # ── поиск ссылок на папки ────────────────────────────────────────────────
    async def _discover_folders(self, client: httpx.AsyncClient) -> set[str]:
        scanned = set(self._read_lines(SCAN_CACHE))
        new_topics: list[str] = []
        for page in FORUM_PAGES:
            try:
                r = await client.get(page, timeout=15)
                if r.status_code != 200:
                    continue
            except httpx.HTTPError:
                continue
            for path in _TOPIC_RE.findall(r.text):
                url = "https://7themes.su" + path
                if url not in scanned and url not in new_topics:
                    new_topics.append(url)

        log.info("[yandex] новых тем на проверку: %d", len(new_topics))
        found: set[str] = set()
        for topic in new_topics[:MAX_TOPICS_PER_REFRESH]:
            scanned.add(topic)
            found.update(await self._scan_topic(client, topic))

        self._write_lines(SCAN_CACHE, sorted(scanned))
        log.info("[yandex] найдено ссылок на яндекс-ресурсы: %d", len(found))
        return found

    async def _scan_topic(self, client: httpx.AsyncClient, topic: str) -> set[str]:
        """Сканирует тему и её следующие страницы, выуживая ссылки на Яндексе.

        Ссылки на страницы темы имеют тот же адрес, что и сама тема, отличается
        только последняя цифра (/forum/<раздел>-<тема>-<страница>).
        """
        found: set[str] = set()
        base = topic.rsplit("-", 1)[0]  # /forum/<раздел>-<тема>
        seen_pages: set[str] = set()
        queue: list[str] = [topic]
        while queue:
            page_url = queue.pop(0)
            if page_url in seen_pages:
                continue
            seen_pages.add(page_url)
            try:
                r = await client.get(page_url, timeout=15)
                if r.status_code != 200:
                    continue
            except httpx.HTTPError:
                continue
            found.update(m.rstrip(".,;") for m in _YANDEX_RE.findall(r.text))
            # ссылки на следующие страницы этой же темы
            for path in set(_TOPIC_RE.findall(r.text)):
                if not path.startswith(base + "-"):
                    continue  # это чья-то чужая тема, её трогаем позже отдельно
                nxt = "https://7themes.su" + path
                if nxt not in seen_pages and len(seen_pages) < MAX_PAGES_PER_TOPIC:
                    queue.append(nxt)
        return found

    # ── работа с файлами-списками ────────────────────────────────────────────
    @classmethod
    def _load_folders(cls) -> set[str]:
        return {line for line in cls._read_lines(FOLDERS_FILE) if line.startswith(("https://", "http://"))}

    @classmethod
    def _save_folders(cls, folders: set[str]) -> None:
        cls._write_lines(FOLDERS_FILE, sorted(folders))

    @staticmethod
    def _read_lines(path: pathlib.Path) -> list[str]:
        if not path.exists():
            return []
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            return []  # битый/не UTF-8 файл списка — считаем пустым
        return [line.strip() for line in text.splitlines() if line.strip()]

    @staticmethod
    def _write_lines(path: pathlib.Path, lines: list[str]) -> None:
        config.ensure_dirs()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def _public_is_file(text: str) -> bool:
    """Публичная ссылка ведёт на один файл, а не на папку."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return False
    return bool(isinstance(data, dict) and data.get("type") == "file")


def _category_for(name: str) -> str | None:
    lower = name.lower()
    return next((c for ext, c in EXT_CATEGORY.items() if lower.endswith(ext)), None)


def parse_public_folder(text: str, folder_url: str) -> list[CatalogItem]:
    """Чистый парсер ответа Public API (fixture-тесты)."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    out: list[CatalogItem] = []

    # Ссылка вела на один файл, а не на папку.
    if data.get("type") == "file":
        name = str(data.get("name", ""))
        category = _category_for(name)
        if name and category:
            out.append(
                CatalogItem(
                    title=name,
                    category=category,
                    source_url=folder_url,
                    # прямая ссылка дозапрашивается в fetch_items через /download без path
                    download_url="",
                    os_target=parse_os_target(name),
                )
            )
        return out

    embedded = (data.get("_embedded") or {})
    for item in embedded.get("items", []):
        name = str(item.get("name", ""))
        if item.get("type") != "file" or not name:
            continue
        category = _category_for(name)
        if category is None:
            continue  # не-кастомизационный файл — пропускаем
        out.append(
            CatalogItem(
                title=name,
                category=category,
                source_url=folder_url,
                # прямая ссылка дозапрашивается через /public/resources/download в fetch_items
                download_url="",
                os_target=parse_os_target(name),
            )
        )
    return out
