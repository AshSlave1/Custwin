"""GitHub REST API — главный источник (стабилен из РФ).

Стратегия (по ТЗ): поиск репозиториев по topics (windows-theme, windows10-theme,
desktop-customization, cursor-set, sound-scheme), затем поиск ссылки на ФАЙЛ
пакета (по порядку): последний релиз через HTML-страницы github.com
(`releases.atom` → `expanded_assets`, лимитом API не ограничено) → тот же
релиз через REST API (`/releases/latest`, пока не исчерпан лимит) → README
(прямые ссылки на .zip/.theme/.msstyles/.cur/.ani/.wav) → пусто. Пустой
`download_url` — честный признак «применять нечего» (карточка в UI неактивна).
Токен — только из config.json (правило 6); без токена работаем с публичными
лимитами: при их исчерпании API-обогащение прекращается, HTML-путь релизов и
README-фолбэк (raw.githubusercontent.com) продолжают работать.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, unquote, urlparse

import httpx

from assets import strings
from catalog.models import CatalogItem
from catalog.os_target import parse_os_target
from core import config
from core.logger import get
from crawler.base import BaseCrawler

log = get(__name__)

API = "https://api.github.com"
WEB = "https://github.com"

#: topic → категория каталога
TOPICS: dict[str, str] = {
    "windows-theme": "themes",
    "windows10-theme": "themes",
    "desktop-customization": "themes",
    "cursor-set": "cursors",
    "cursors": "cursors",
    "sound-scheme": "sounds",
    "windows-icons": "icons",
    "wallpaper-engine": "wallpaper",
    "taskbar": "taskbar",
}

#: Расширения «пакет кастомизации» для поиска прямых ссылок в README.
PACKAGE_EXT = re.compile(
    r"https?://[^\s)>\]\"']+\.(?:zip|7z|theme|msstyles|themepack|deskthemepack|cur|ani|wav|ip)(?:\?[^\s)>\]\"']*)?",
    re.IGNORECASE,
)

#: Расширения файла пакета по категории каталога (для отбора ассетов релиза).
CATEGORY_EXT: dict[str, frozenset[str]] = {
    "themes": frozenset({".zip", ".theme", ".themepack", ".deskthemepack", ".msstyles"}),
    "cursors": frozenset({".zip", ".cur", ".ani", ".inf"}),
    "sounds": frozenset({".zip", ".wav"}),
    "icons": frozenset({".zip", ".ip", ".ico"}),
    "wallpaper": frozenset({".zip", ".png", ".jpg", ".jpeg"}),
    "taskbar": frozenset({".zip"}),
}

#: Маркеры «это сборка для Windows» и «это исходники» в имени ассета.
_WIN_TOKEN = re.compile(r"\b(windows|win10|win11|win)\b")
_SRC_TOKEN = re.compile(r"\b(src|source)\b")
#: Мусорные варианты: сборки не под ту архитектуру / отладочные.
_BAD_TOKEN = re.compile(r"\b(arm64|aarch64|arm|debug|dbg|symbols|pdb)\b")

_ATOM_ENTRY_ID = re.compile(r"<id>tag:github\.com,2008:Repository/\d+/([^<]+)</id>")
_ASSET_HREF = re.compile(r'href="(/[^"]+/releases/download/[^"]+)"')

README_CANDIDATES = ("README.md", "readme.md", "README.MD", "Readme.md")


@dataclass
class _ApiState:
    """Состояние бюджета GitHub API на один прогон краулера."""

    blocked: bool = False


class GitHubCrawler(BaseCrawler):
    """Краулер GitHub REST API (topics → релизы/README → ссылка на пакет)."""

    name = "github"
    ping_url = API
    categories = tuple(set(TOPICS.values()))

    def __init__(self, token: str | None = None) -> None:
        # Токен — только из конфига; пустая строка = анонимный доступ.
        self._token = token if token is not None else config.load().github_token

    def _headers(self) -> dict[str, str]:
        h = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Veneer/{strings.APP_VERSION}",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._token:
            h["Authorization"] = f"Bearer {self._token}"
        return h

    async def fetch_items(self, client: httpx.AsyncClient) -> list[CatalogItem]:
        items: list[CatalogItem] = []
        branches: dict[str, tuple[str, str]] = {}  # source_url → (full_name, ветка)
        seen: set[str] = set()
        for topic, category in TOPICS.items():
            url = f"{API}/search/repositories"
            params: dict[str, str | int] = {"q": f"topic:{topic}", "sort": "stars", "per_page": 20}
            try:
                r = await client.get(url, params=params, headers=self._headers(), timeout=10)
                if r.status_code != 200:
                    continue  # лимит/ошибка — источник не виноват, пропускаем topic
                branches.update(parse_branches_json(r.text))
                for it in parse_search_json(r.text, category):
                    if it.source_url in seen:
                        continue  # репозиторий в нескольких topics — категория первого
                    seen.add(it.source_url)
                    items.append(it)
            except httpx.HTTPError:
                continue
        await self._enrich(client, items, branches)
        with_url = sum(1 for i in items if i.download_url)
        log.info("[github] карточек: %d, со ссылкой на пакет: %d", len(items), with_url)
        return [self.mark(i) for i in items]

    async def _enrich(
        self,
        client: httpx.AsyncClient,
        items: list[CatalogItem],
        branches: dict[str, tuple[str, str]],
    ) -> None:
        """Проставить download_url = ссылка на файл пакета (релиз → README → пусто)."""
        state = _ApiState()
        for it in items:
            full, branch = branches.get(it.source_url, ("", ""))
            if not full:
                continue
            it.download_url = await self._package_url(client, full, branch, it.category, state)

    async def _package_url(
        self,
        client: httpx.AsyncClient,
        full_name: str,
        branch: str,
        category: str,
        state: _ApiState,
    ) -> str:
        """Ассет последнего релиза: HTML-страницы github.com → API (если не упёрлись
        в лимит) → ссылка из README → пусто."""
        url, html_ok = await self._atom_package_url(client, full_name, category)
        if url:
            return url
        if not html_ok and not state.blocked:
            url = await self._api_package_url(client, full_name, category, state)
            if url:
                return url
        return await self._readme_package_url(client, full_name, branch, category)

    async def _api_package_url(
        self,
        client: httpx.AsyncClient,
        full_name: str,
        category: str,
        state: _ApiState,
    ) -> str:
        """`GET /repos/{full}/releases/latest` → лучший ассет. Лимит API → state.blocked."""
        try:
            r = await client.get(
                f"{API}/repos/{full_name}/releases/latest",
                headers=self._headers(),
                timeout=10,
            )
        except httpx.HTTPError:
            return ""
        if r.status_code == 200:
            if r.headers.get("x-ratelimit-remaining") == "0":
                state.blocked = True
            return parse_release_json(r.text, category)
        if r.status_code in (403, 429):
            state.blocked = True
            log.warning("[github] лимит API исчерпан — релизы дальше читаем с HTML-страниц")
        # 404 — релизов нет, это норма
        return ""

    async def _atom_package_url(
        self, client: httpx.AsyncClient, full_name: str, category: str
    ) -> tuple[str, bool]:
        """Ассет последнего релиза через `releases.atom` + `expanded_assets` (без лимита API).

        Возвращает (url, html_ok): html_ok=True — фид и страница ассетов разобраны
        (релизов нет или в них нет подходящего файла); False — HTML-путь не сработал,
        можно пробовать API.
        """
        try:
            r = await client.get(f"{WEB}/{full_name}/releases.atom", headers=self._html_headers(), timeout=10)
            if r.status_code != 200:
                return "", False
            tag = parse_atom_latest_tag(r.text)
            if not tag:
                return "", True  # релизов нет
            r2 = await client.get(
                f"{WEB}/{full_name}/releases/expanded_assets/{quote(tag, safe='')}",
                headers=self._html_headers(),
                timeout=10,
            )
            if r2.status_code != 200:
                return "", False
            return pick_asset(parse_expanded_assets_html(r2.text, full_name), category), True
        except httpx.HTTPError:
            return "", False

    def _html_headers(self) -> dict[str, str]:
        return {"User-Agent": f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) Veneer/{strings.APP_VERSION}"}

    async def _readme_package_url(
        self, client: httpx.AsyncClient, full_name: str, branch: str, category: str
    ) -> str:
        """Прямая ссылка на пакет из README (raw.githubusercontent.com, без лимита API)."""
        try:
            r = await client.get(readme_probe_url(full_name, branch), timeout=10)
        except httpx.HTTPError:
            return ""
        if r.status_code != 200:
            return ""
        return first_package_link(r.text, category, full_name)


def parse_search_json(text: str, category: str) -> list[CatalogItem]:
    """Чистый парсер ответа /search/repositories (тестируется на fixture).

    `download_url` здесь пуст: ссылку на пакет находит `fetch_items` (сеть).
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    out: list[CatalogItem] = []
    for repo in data.get("items", []):
        name = str(repo.get("full_name", ""))
        if not name:
            continue
        description = str(repo.get("description") or "")
        stars = float(repo.get("stargazers_count") or 0)
        raw_url = str(repo.get("html_url", ""))
        out.append(
            CatalogItem(
                title=str(repo.get("name", name)),
                category=category,
                source_url=raw_url,
                preview_url=f"https://opengraph.githubassets.com/1/{name}",
                description=description,
                os_target=parse_os_target(str(repo.get("name", "")), description),
                author=name.split("/")[0],
                license=str((repo.get("license") or {}).get("spdx_id") or ""),
                rating=min(5.0, stars / 200.0),  # нормировка звёзд в 0..5
                version=str(repo.get("pushed_at") or "")[:10],  # пока дата обновления вместо номера версии
            )
        )

    return out


def parse_branches_json(text: str) -> dict[str, tuple[str, str]]:
    """html_url → (full_name, default_branch) из ответа поиска (для RAW-ссылок)."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    out: dict[str, tuple[str, str]] = {}
    for repo in data.get("items", []):
        url = str(repo.get("html_url") or "")
        name = str(repo.get("full_name") or "")
        if url and name:
            out[url] = (name, str(repo.get("default_branch") or "main"))
    return out


def parse_atom_latest_tag(text: str) -> str:
    """Тег последнего релиза из releases.atom ("" — релизов нет)."""
    m = _ATOM_ENTRY_ID.search(text or "")
    return m.group(1).strip() if m else ""


def parse_expanded_assets_html(html: str, full_name: str) -> list[dict[str, Any]]:
    """Ассеты из фрагмента `/releases/expanded_assets/{tag}` → формат `pick_asset`.

    Ссылки относительные (`/owner/repo/releases/download/tag/name`) — превращаем
    в абсолютные `https://github.com...`.
    """
    prefix = "/" + full_name.lower() + "/"
    out: list[dict[str, Any]] = []
    for href in _ASSET_HREF.findall(html or ""):
        if not href.lower().startswith(prefix):
            continue
        out.append({"name": unquote(href.rsplit("/", 1)[-1]), "browser_download_url": WEB + href})
    return out


def parse_release_json(text: str, category: str) -> str:
    """Ссылка на лучший ассет последнего релиза (или "" — подходящих нет)."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return ""
    if not isinstance(data, dict):
        return ""
    assets = data.get("assets")
    if not isinstance(assets, list):
        return ""
    return pick_asset([a for a in assets if isinstance(a, dict)], category)


def pick_asset(assets: list[dict[str, Any]], category: str) -> str:
    """Выбрать файл пакета среди ассетов релиза.

    Приоритет: расширение подходит категории; не «src/source» и не «arm/debug»;
    `.zip` важнее одиночного файла; «win/windows» или слово категории в имени —
    плюс; при равенстве — порядок API (первый).
    """
    allowed = CATEGORY_EXT.get(category, frozenset())
    stem = category.rstrip("s")
    best_key: tuple[int, int, int] | None = None
    best_url = ""
    for order, asset in enumerate(assets):
        low = str(asset.get("name") or "").lower()
        url = str(asset.get("browser_download_url") or "")
        if not url or not any(low.endswith(ext) for ext in allowed):
            continue
        # Меньше — лучше: не-мусор → больше очков → раньше в списке API.
        score = 0
        if low.endswith(".zip"):
            score += 2
        if _WIN_TOKEN.search(low) or stem in low:
            score += 1
        bad = bool(_SRC_TOKEN.search(low) or _BAD_TOKEN.search(low))
        key = (int(bad), -score, order)
        if best_key is None or key < best_key:
            best_key = key
            best_url = url
    return best_url


def first_package_link(readme_text: str, category: str, full_name: str = "") -> str:
    """Прямая ссылка на файл пакета из README.

    Без `full_name` — первая ссылка с подходящим расширением. С `full_name`
    принимаются только ссылки этого же репозитория: чужие (шрифты, архивы
    исходников, зеркала на GitLab — там прямая загрузка отдаёт 403) дают "".
    HTML-страницы `.../blob/...` переводятся в raw. Ссылки с `/discord/`
    пропускаются: у тем BetterDiscord то же расширение `.theme`, это не тема
    Windows.
    """
    allowed = CATEGORY_EXT.get(category, frozenset())
    for url in extract_package_links(readme_text):
        url = _raw_blob_url(url)
        path = urlparse(url).path.lower()
        if "/discord/" in path:
            continue
        if not any(path.endswith(ext) for ext in allowed):
            continue
        if _belongs_to(url, full_name):
            return url
    return ""


def _belongs_to(url: str, full_name: str) -> bool:
    """Ссылка ведёт в этот же репозиторий на GitHub (или пустой full_name)."""
    if not full_name:
        return True
    if urlparse(url).netloc.lower() not in (
        "github.com",
        "raw.githubusercontent.com",
        "objects.githubusercontent.com",
    ):
        return False
    p = urlparse(url)
    prefix = "/" + full_name.lower()
    return p.path.lower().startswith(prefix + "/") or p.path.lower() == prefix


def _raw_blob_url(url: str) -> str:
    """github.com/o/r/blob/branch/path → raw.githubusercontent.com/o/r/branch/path."""
    p = urlparse(url)
    if p.netloc.lower() != "github.com":
        return url
    parts = p.path.strip("/").split("/")  # owner, repo, blob, branch, *path
    if len(parts) >= 5 and parts[2] == "blob":
        return f"https://raw.githubusercontent.com/{parts[0]}/{parts[1]}/{parts[3]}/{'/'.join(parts[4:])}"
    return url


def readme_probe_url(repo_full_name: str, branch: str) -> str:
    """URL README для последующего поиска прямых ссылок на пакеты."""
    return f"https://raw.githubusercontent.com/{repo_full_name}/{branch}/README.md"


def extract_package_links(readme_text: str) -> list[str]:
    """Чистая функция: прямые ссылки на пакеты из текста README (fixture-тесты)."""
    seen: set[str] = set()
    out: list[str] = []
    for m in PACKAGE_EXT.finditer(readme_text or ""):
        url = m.group(0).rstrip(".,;")
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out
