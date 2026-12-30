"""Парсеры источников на fixture-файлах (без сети).

Проверяем устойчивость к: пустой странице, отсутствию превью, битым/нецелевым
ссылкам, дублям, изменённой вёрстке.
"""
from __future__ import annotations

import asyncio
from typing import Any

from conftest import FIXTURES  # type: ignore[import-not-found]

from catalog.models import CatalogItem
from crawler.deviantart import DeviantArtCrawler, parse_deviation_page, parse_search_page
from crawler.forums import parse_topic_attachment, parse_topic_detail, parse_topic_list
from crawler.github import extract_package_links, parse_search_json
from crawler.telegram import parse_channel_page
from crawler.wincustomize import parse_gallery


def test_github_readme_links() -> None:
    text = (FIXTURES / "github_readme.md").read_text(encoding="utf-8")
    links = extract_package_links(text)
    assert "https://github.com/example/fluent-dark/releases/download/v2.1/FluentDark-22H2.zip" in links
    assert "https://example.com/files/FluentDark-legacy.theme" in links
    # preview.png и ссылки без «пакетных» расширений не попадают в список
    assert all(not link.endswith(".png") for link in links)
    # дубли удаляются
    assert len(links) == len(set(links))


def test_github_readme_empty_is_safe() -> None:
    assert extract_package_links("") == []


def test_github_search_json_parses() -> None:
    payload = (
        '{"items":[{"full_name":"user/theme","name":"theme","description":"dark 22H2",'
        '"stargazers_count":400,"html_url":"https://github.com/user/theme","default_branch":"main",'
        '"license":{"spdx_id":"MIT"}}]}'
    )
    items = parse_search_json(payload, "themes")
    assert len(items) == 1
    assert items[0].author == "user"
    assert items[0].os_target == "22H2"
    assert items[0].rating == 2.0  # 400/200


def test_github_search_json_broken() -> None:
    assert parse_search_json("не json", "themes") == []
    assert parse_search_json('{"items":[{}]}', "themes") == []  # без full_name — пропуск


def test_telegram_fixture() -> None:
    html = (FIXTURES / "telegram_channel.html").read_text(encoding="utf-8")
    items = parse_channel_page(html, "test_channel")
    urls = [i.download_url for i in items]
    assert "https://cdn.telegram.org/file/mac-cursors-21H2.zip" in urls
    assert "https://cdn.telegram.org/file/WinSounds.wav" in urls
    # .txt не является пакетом кастомизации — пропускается
    assert all(not u.endswith(".txt") for u in urls)
    cursors = [i for i in items if i.category == "cursors"]
    assert cursors and cursors[0].os_target == "21H2"


def test_telegram_empty_page() -> None:
    assert parse_channel_page("", "x") == []
    assert parse_channel_page("<html><body></body></html>", "x") == []


def test_wincustomize_missing_blocks_is_safe() -> None:
    assert parse_gallery("", "themes") == []
    # Изменённая вёрстка без div.item → пустой список, не исключение.
    assert parse_gallery("<html><body><div class='other'>x</div></body></html>", "themes") == []


def test_wincustomize_duplicates_removed() -> None:
    html = (
        "<div class='item'><a href='/t/1'><span class='item-title'>A</span></a></div>"
        "<div class='item'><a href='/t/1'><span class='item-title'>A copy</span></a></div>"
    )
    items = parse_gallery(html, "themes")
    assert len(items) == 1
    assert items[0].title == "A"


def test_forums_selector_fallback() -> None:
    ipb = (
        "<ul><li class='ipsDataItem'>"
        "<a class='ipsDataItem_title' href='/topic/9-x/'>Тема 22H2</a>"
        "</li></ul>"
    )
    items = parse_topic_list(ipb, "https://forum.example", "themes")
    assert len(items) == 1
    assert items[0].source_url == "https://forum.example/topic/9-x/"
    assert items[0].os_target == "22H2"
    assert parse_topic_list("", "https://forum.example", "themes") == []


def test_deviantart_detail_page_extracts_download_and_preview() -> None:
    html = """
    <html><head><meta name="description" content="Тёмная тема для Windows 10/11"></head>
    <body>
      <div class="dev-description">Описание работы</div>
      <a href="https://www.deviantart.com/download/123456789/Fluent-Dark.zip">Скачать</a>
      <img src="https://orig00.deviantart.net/abc/avatar.png">
      <img src="https://orig00.deviantart.net/def/preview.jpg">
    </body></html>
    """
    detail = parse_deviation_page(html, "https://www.deviantart.com/artist/art/Fluent-Dark-1")
    assert detail.download_url == "https://www.deviantart.com/download/123456789/Fluent-Dark.zip"
    assert detail.preview_url == "https://orig00.deviantart.net/def/preview.jpg"
    assert "Описание" in detail.description
    # Битая/пустая страница — честно пустые поля, без исключений.
    empty = parse_deviation_page("", "https://www.deviantart.com")
    assert empty.download_url == "" and empty.description == ""


def test_deviantart_search_page_picks_up_preview() -> None:
    html = (
        "<a href='https://www.deviantart.com/artist/art/Dark-123'>"
        "<img src='https://orig00.deviantart.net/x/p.jpg'><span>Dark</span></a>"
    )
    items = parse_search_page(html, "themes")
    assert len(items) == 1
    assert items[0].preview_url == "https://orig00.deviantart.net/x/p.jpg"
    assert items[0].title == "Dark"


class _FakeResponse:
    def __init__(self, text: str, status_code: int = 200) -> None:
        self.text = text
        self.status_code = status_code


class _FakeClient:
    """Минимальный клиент httpx: поиск отдаёт список, страница работы — download."""

    def __init__(self, pages: dict[str, str]) -> None:
        self._pages = pages
        self.seen: list[str] = []

    async def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.seen.append(url)
        for key, text in self._pages.items():
            if key in url:
                return _FakeResponse(text)
        return _FakeResponse("", status_code=404)


def test_deviantart_crawler_enriches_download_url() -> None:
    search = (
        "<a href='https://www.deviantart.com/artist/art/Dark-123'>Dark Theme</a>"
    )
    detail = "<a href='https://www.deviantart.com/download/123/Dark.zip'>Скачать</a>"
    client = _FakeClient({"search?q=windows%2010%20theme": search, "/art/Dark-123": detail})
    crawler = DeviantArtCrawler()
    items = asyncio.run(crawler.fetch_items(client))  # type: ignore[arg-type]
    assert len(items) == 1
    assert items[0].download_url == "https://www.deviantart.com/download/123/Dark.zip"
    assert items[0].source == "deviantart"


def test_forums_attachment_parser() -> None:
    html = """
    <div class="postContent">Описание темы</div>
    <a href="/index.php?app=core&amp;module=attach&amp;section=attach&amp;attach_id=42">Скачать архив</a>
    <a href="https://forum.example/download/42/Fluent.zip">Fluent.zip</a>
    """
    # Прямая ссылка на файл важнее общей ссылки на вложение.
    assert parse_topic_attachment(html, "https://forum.example/topic/1") == (
        "https://forum.example/download/42/Fluent.zip"
    )
    # Если есть только IPB-вложение — берём его и делаем абсолютным.
    only_attach = "<a href='/index.php?app=core&amp;module=attach&amp;attach_id=42'>архив</a>"
    assert parse_topic_attachment(only_attach, "https://forum.example/topic/1") == (
        "https://forum.example/index.php?app=core&module=attach&attach_id=42"
    )
    assert parse_topic_attachment("<a href='/index.php'>без вложения</a>", "https://forum.example") == ""
    assert parse_topic_attachment("", "https://forum.example") == ""
    desc, _preview = parse_topic_detail(html, "https://forum.example/topic/1")
    assert desc == "Описание темы"


class _ForumClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.calls.append(url)
        if "forum.example/list" in url:
            return _FakeResponse(
                "<li class='ipsDataItem'>"
                "<a class='ipsDataItem_title' href='https://forum.example/topic/1'>Тема 22H2</a>"
                "</li>"
            )
        return _FakeResponse(
            "<div class='ipsContained'>Описание</div>"
            "<a href='https://forum.example/download/1/Fluent.zip'>Файл</a>"
        )


def test_forums_crawler_sets_attachment_download_url() -> None:
    from crawler.forums import ForumsCrawler

    crawler = ForumsCrawler([("https://forum.example/list", "themes")])
    items = asyncio.run(crawler.fetch_items(_ForumClient()))  # type: ignore[arg-type]
    assert len(items) == 1
    assert items[0].download_url == "https://forum.example/download/1/Fluent.zip"
    assert items[0].description == "Описание"
    assert items[0].source == "forums"
    assert isinstance(items[0], CatalogItem)


def test_page_cache_roundtrip_and_ttl(monkeypatch: Any) -> None:
    from crawler import page_cache

    page_cache.write("https://example.test/a", {"title": "A", "empty": ""})
    assert page_cache.read("https://example.test/a") == {"title": "A"}
    assert page_cache.read("https://example.test/missing") is None
    # Протухшая запись не отдаётся.
    page_cache.write("https://example.test/old", {"title": "Old"}, now=1.0)
    assert page_cache.read("https://example.test/old", now=1.0 + page_cache.TTL_SEC + 1) is None
    # Пустые поля не пишутся вовсе.
    page_cache.write("https://example.test/empty", {"title": "", "x": ""})
    assert page_cache.read("https://example.test/empty") is None


def test_page_cache_remembers_enrichment_offline() -> None:
    """Повторное обогащение DeviantArt берёт страницу из кэша, если сеть молчит."""
    import httpx

    from crawler import page_cache

    class BrokenClient:
        async def get(self, url: str, **kwargs: Any) -> Any:
            raise httpx.ConnectError("нет сети")

    url = "https://www.deviantart.com/artist/art/Dark-1"
    page_cache.write(
        url,
        {"download_url": "https://www.deviantart.com/download/1/Dark.zip", "description": "описание"},
    )
    crawler = DeviantArtCrawler()
    item = CatalogItem(title="Dark", category="themes", source_url=url, source="deviantart")
    asyncio.run(crawler._enrich(BrokenClient(), [item]))  # type: ignore[arg-type]
    assert item.download_url == "https://www.deviantart.com/download/1/Dark.zip"
    assert item.description == "описание"
