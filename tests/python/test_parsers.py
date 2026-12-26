"""Парсеры источников на fixture-файлах (без сети).

Проверяем устойчивость к: пустой странице, отсутствию превью, битым/нецелевым
ссылкам, дублям, изменённой вёрстке.
"""
from __future__ import annotations

from conftest import FIXTURES  # type: ignore[import-not-found]

from crawler.forums import parse_topic_list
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
