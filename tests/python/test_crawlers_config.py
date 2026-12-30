"""Краулеры: настройки из config.json, честный пропуск ненастроенных, парсеры DA/VK."""
from __future__ import annotations

from pathlib import Path

import pytest

from assets import strings
from core import config
from crawler import ALL_CRAWLERS, build_crawlers, missing_settings
from crawler.deviantart import parse_search_page
from crawler.vk import parse_wall_json

DEVIANT_HTML = """
<html><body>
<a href="https://www.deviantart.com/artist/art/Windows-10-Dark-Theme-123456789">Dark Theme</a>
<a href="https://www.deviantart.com/artist/art/Windows-10-Dark-Theme-123456789">дубль</a>
<a href="/browse/popular">не отклонение</a>
</body></html>
"""

WALL_JSON = """
{"response": {"items": [
  {"text": "Тема: https://cdn.example/themes/Neon.zip и курсоры https://cdn.example/cursors/Blue.cur"},
  {"text": "ещё раз https://cdn.example/themes/Neon.zip"},
  {"text": "картинка https://cdn.example/preview.png"}
]}}
"""


@pytest.fixture
def cfg_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    return path


def test_config_roundtrip_keeps_source_settings(cfg_file: Path) -> None:
    cfg = config.Config(
        telegram_channels=["windows_customization", "themes_daily"],
        vk_group="winclub",
        vk_token="vk-token",
        sources=config.SourcesConfig(forum_sections=[["https://7themes.su/forum/22", "themes"]]),
    )
    config.save(cfg)
    loaded = config.load()
    assert loaded.telegram_channels == ["windows_customization", "themes_daily"]
    assert loaded.vk_group == "winclub"
    assert loaded.vk_token == "vk-token"
    assert loaded.sources.forum_sections == [["https://7themes.su/forum/22", "themes"]]


def test_old_config_without_new_fields_loads(cfg_file: Path) -> None:
    cfg_file.write_text('{"github_token": "old", "language": "en"}', encoding="utf-8")
    loaded = config.load()
    assert loaded.github_token == "old"
    assert loaded.telegram_channels == []
    assert loaded.vk_group == "" and loaded.vk_token == ""


def test_default_config_marks_vk_telegram_forums_unconfigured() -> None:
    missing = missing_settings(config.Config())
    assert set(missing) == {"vk", "telegram", "forums"}
    assert "vk_group" in missing["vk"] and "vk_token" in missing["vk"]


def test_configured_sources_report_no_missing_fields() -> None:
    cfg = config.Config(
        telegram_channels=["ch"],
        vk_group="winclub",
        vk_token="tok",
        sources=config.SourcesConfig(forum_sections=[["https://7themes.su/forum/22", "themes"]]),
    )
    assert missing_settings(cfg) == {}


def test_build_crawlers_passes_user_settings() -> None:
    cfg = config.Config(
        github_token="gh",
        telegram_channels=["ch1"],
        vk_group="winclub",
        vk_token="tok",
        sources=config.SourcesConfig(forum_sections=[["https://7themes.su/forum/22", "themes"]]),
    )
    crawlers = {c.name: c for c in build_crawlers(cfg)}
    assert set(crawlers) == {cls.name for cls in ALL_CRAWLERS}
    assert crawlers["github"]._token == "gh"  # type: ignore[attr-defined]
    assert crawlers["telegram"]._channels == ["ch1"]  # type: ignore[attr-defined]
    assert crawlers["vk"]._group == "winclub"  # type: ignore[attr-defined]
    assert crawlers["vk"]._token == "tok"  # type: ignore[attr-defined]
    assert crawlers["forums"]._sections == [("https://7themes.su/forum/22", "themes")]  # type: ignore[attr-defined]


def test_deviantart_search_page_parses_art_links() -> None:
    items = parse_search_page(DEVIANT_HTML, "cursors")
    assert [i.source_url for i in items] == [
        "https://www.deviantart.com/artist/art/Windows-10-Dark-Theme-123456789"
    ]
    item = items[0]
    assert item.title == "Dark Theme"
    assert item.author == "artist"
    assert item.category == "cursors"
    assert item.os_target == "unknown"
    assert parse_search_page("", "themes") == []


def test_deviantart_page_without_art_links_is_empty() -> None:
    html = "<html><body><p>JavaScript рендер без карточек</p></body></html>"
    assert parse_search_page(html, "themes") == []


def test_vk_wall_json_extracts_buy_packages() -> None:
    items = parse_wall_json(WALL_JSON, "winclub")
    assert [i.download_url for i in items] == [
        "https://cdn.example/themes/Neon.zip",
        "https://cdn.example/cursors/Blue.cur",
    ]
    assert [i.category for i in items] == ["themes", "cursors"]
    assert all(i.source_url == "https://vk.com/winclub" for i in items)
    assert all(i.author == "winclub" for i in items)


def test_vk_wall_json_broken_and_empty() -> None:
    assert parse_wall_json("не json", "g") == []
    assert parse_wall_json("{}", "g") == []
    assert parse_wall_json('{"response": {"items": []}}', "g") == []


def test_vk_wall_json_multiple_posts_icons_and_os_target() -> None:
    wall = """
    {"response": {"items": [
      {"text": "Набор иконок Win11 22H2 https://cdn.example/icons/White.ip"},
      {"text": "Обои и тема https://cdn.example/packs/Flow.themepack?dl=1"},
      {"text": "дубль https://cdn.example/icons/White.ip"},
      {"text": "архив https://cdn.example/z/Pack.7z"}
    ]}}
    """
    items = parse_wall_json(wall, "themes_ru")
    assert [i.download_url for i in items] == [
        "https://cdn.example/icons/White.ip",
        "https://cdn.example/packs/Flow.themepack?dl=1",
        "https://cdn.example/z/Pack.7z",
    ]
    assert [i.category for i in items] == ["icons", "themes", "themes"]
    assert items[0].os_target == "22H2"
    assert items[0].title == "White.ip"
    assert items[1].title == "Flow.themepack"


def test_config_roundtrip_keeps_mirror_settings(cfg_file: Path) -> None:
    cfg = config.Config(
        sources=config.SourcesConfig(mirrors_enabled=True, mirrors=["https://m.example/{url}"])
    )
    config.save(cfg)
    loaded = config.load()
    assert loaded.sources.mirrors_enabled is True
    assert loaded.sources.mirrors == ["https://m.example/{url}"]
    # По умолчанию зеркала выключены.
    assert config.SourcesConfig().mirrors_enabled is False


def test_empty_forum_section_entries_are_ignored() -> None:
    cfg = config.Config(sources=config.SourcesConfig(forum_sections=[["only-one"]]))
    crawlers = {c.name: c for c in build_crawlers(cfg)}
    assert crawlers["forums"]._sections == []  # type: ignore[attr-defined]


def test_source_note_strings_have_english_translation() -> None:
    strings.set_language("en")
    try:
        assert "not configured" in strings.SOURCE_NOT_CONFIGURED
        assert "did not respond" in strings.SOURCE_TIMEOUT_NOTE
    finally:
        strings.set_language("ru")
        assert "не настроен" in strings.SOURCE_NOT_CONFIGURED


def test_config_roundtrip_keeps_catalog_view(cfg_file: Path) -> None:
    cfg = config.Config(
        catalog_sort="name",
        catalog_os_filter="win11",
        catalog_link_filter="with",
        catalog_source_filter="vk",
        catalog_installed_filter="yes",
    )
    config.save(cfg)
    loaded = config.load()
    assert loaded.catalog_sort == "name"
    assert loaded.catalog_os_filter == "win11"
    assert loaded.catalog_link_filter == "with"
    assert loaded.catalog_source_filter == "vk"
    assert loaded.catalog_installed_filter == "yes"
    defaults = config.Config()
    assert defaults.catalog_sort == "rating"
    assert defaults.catalog_os_filter == "any"
    assert defaults.catalog_link_filter == "any"
    assert defaults.catalog_source_filter == ""
    assert defaults.catalog_installed_filter == "any"


def test_config_rejects_unknown_catalog_view_values(cfg_file: Path) -> None:
    cfg_file.write_text(
        '{"catalog_sort": "bogus", "catalog_os_filter": "win7", '
        '"catalog_link_filter": "maybe", "catalog_installed_filter": 1, '
        '"catalog_source_filter": ["not", "a", "string"]}',
        encoding="utf-8",
    )
    loaded = config.load()
    assert loaded.catalog_sort == "rating"
    assert loaded.catalog_os_filter == "any"
    assert loaded.catalog_link_filter == "any"
    assert loaded.catalog_installed_filter == "any"
    assert loaded.catalog_source_filter == ""
