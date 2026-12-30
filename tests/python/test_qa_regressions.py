"""Регрессии QA-прохода: повреждённый конфиг, длинные имена файлов,
режим темы «как в системе», первый опрос системной темы."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from core import config
from downloader.downloader import _shorten


def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("LOGS_DIR", "SNAPSHOTS_DIR", "DOWNLOADS_DIR"):
        monkeypatch.setattr(config, name, tmp_path / name.lower())
    cfg_path = tmp_path / "config.json"
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    monkeypatch.setattr(config, "CONFIG_PATH", cfg_path)
    return cfg_path


def test_config_corrupt_json_falls_back_and_keeps_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    cfg_path = _isolate(tmp_path, monkeypatch)
    cfg_path.write_text("{ битый json", encoding="utf-8")
    with caplog.at_level("WARNING"):
        cfg = config.load()
    assert cfg.theme_mode == "system"
    backup = cfg_path.with_suffix(".json.bad")
    assert backup.read_text(encoding="utf-8") == "{ битый json"
    assert any("config.json повреждён" in r.message for r in caplog.records)


def test_config_wrong_root_type_and_bad_theme_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_path = _isolate(tmp_path, monkeypatch)
    cfg_path.write_text("[1, 2, 3]", encoding="utf-8")
    assert config.load().theme_mode == "system"
    assert cfg_path.with_suffix(".json.bad").exists()

    cfg_path.with_suffix(".json.bad").unlink()
    cfg_path.write_text(json.dumps({"theme_mode": "neon"}), encoding="utf-8")
    assert config.load().theme_mode == "system"


def test_config_bad_sources_section_keeps_token_and_fixes_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Кривой `sources` не должен сбрасывать весь конфиг и терять токен."""
    cfg_path = _isolate(tmp_path, monkeypatch)
    cfg_path.write_text(
        json.dumps(
            {
                "github_token": "ghp_keep",
                "theme_mode": "dark",
                "sources": "oops",
                "telegram_channels": "windows_customization",
            }
        ),
        encoding="utf-8",
    )
    cfg = config.load()
    assert cfg.github_token == "ghp_keep"
    assert cfg.theme_mode == "dark"
    assert cfg.sources == config.SourcesConfig()
    assert cfg.telegram_channels == ["windows_customization"]
    assert not cfg_path.with_suffix(".json.bad").exists()

    cfg_path.write_text(
        json.dumps(
            {
                "github_token": "ghp_keep",
                "sources": {
                    "bogus": 1,
                    "head_timeout_sec": "slow",
                    "head_attempts": "2",
                    "crawl_page_limit": 0,
                    "forum_sections": [["https://f.example/22", "themes"], "мусор"],
                    "mirrors_enabled": "yes",
                    "mirrors": "https://m.example/{url}",
                },
            }
        ),
        encoding="utf-8",
    )
    cfg = config.load()
    assert cfg.github_token == "ghp_keep"
    s = cfg.sources
    assert s.head_timeout_sec == 5.0
    assert s.head_attempts == 2
    assert s.crawl_page_limit == 3
    assert s.forum_sections == [["https://f.example/22", "themes"]]
    assert s.mirrors_enabled is True
    assert s.mirrors == ["https://m.example/{url}"]
    assert not cfg_path.with_suffix(".json.bad").exists()


def test_config_wrong_types_in_plain_fields_do_not_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_path = _isolate(tmp_path, monkeypatch)
    cfg_path.write_text(
        json.dumps(
            {
                "github_token": None,
                "vk_group": 42,
                "vk_token": ["x"],
                "check_updates": "no",
                "telegram_channels": 5,
                "language": None,
                "palette": 7,
                "catalog_source_filter": None,
            }
        ),
        encoding="utf-8",
    )
    cfg = config.load()
    assert cfg.github_token == ""
    assert cfg.vk_group == "" and cfg.vk_token == ""
    assert cfg.check_updates is False
    assert cfg.telegram_channels == []
    assert cfg.language == "system"
    assert cfg.palette == "neon"
    assert cfg.catalog_source_filter == ""


def test_broken_utf8_files_do_not_crash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Не-UTF-8 в кэше, журнале и списке папок — пусто, без падения."""
    from core import journal
    from crawler import page_cache
    from crawler.yandex_disk import YandexDiskCrawler

    page_file = tmp_path / "page_cache.json"
    page_file.write_bytes(b"\xff\xfe\x00not utf8")
    monkeypatch.setattr(page_cache, "cache_path", lambda: page_file)
    assert page_cache.read("https://example.test/a") is None
    page_cache.write("https://example.test/a", {"title": "A"})
    assert page_cache.read("https://example.test/a") == {"title": "A"}

    jfile = tmp_path / "journal.jsonl"
    jfile.write_bytes(b"\xff\xfe\x00")
    monkeypatch.setattr(journal, "JOURNAL_PATH", jfile)
    assert journal.read_all() == []
    assert journal.installed_state() == {}

    broken = tmp_path / "folders.txt"
    broken.write_bytes(b"\xff\xfe\x00")
    assert YandexDiskCrawler._read_lines(broken) == []


def test_shorten_keeps_extension() -> None:
    long_name = "a" * 300 + ".zip"
    out = _shorten(long_name)
    assert len(out) <= 180
    assert out.endswith(".zip")
    assert _shorten("Fluent.zip") == "Fluent.zip"
    assert _shorten("x" * 200) == "x" * 180  # без расширения — просто резка
    assert _shorten("a" * 190 + ".theme").endswith(".theme")


def test_resolve_mode_system_uses_system_flag() -> None:
    from ui.theme import resolve_mode

    assert resolve_mode("light", False) == "light"
    assert resolve_mode("dark", True) == "dark"
    assert resolve_mode("system", True) == "light"
    assert resolve_mode("system", False) == "dark"


class _Info:
    def __init__(self, light: bool) -> None:
        self.apps_use_light_theme = light


def test_theme_watcher_first_poll_reports_system_theme(monkeypatch: pytest.MonkeyPatch) -> None:
    from core import kernel as kernel_mod
    from ui.theme import SystemThemeWatcher

    state: dict[str, Any] = {"light": False}
    monkeypatch.setattr(kernel_mod, "KERNEL_AVAILABLE", True)
    monkeypatch.setattr(kernel_mod, "get_system_info", lambda: _Info(state["light"]))

    seen: list[bool] = []
    watcher = SystemThemeWatcher(config.Config(), seen.append)
    # Свежий watcher без зонда: первый опрос сообщает реальное состояние системы,
    # а не оставляет окно «светлым по умолчанию».
    watcher._poll()
    assert seen == [False]
    watcher._poll()  # без изменений — молчим
    assert seen == [False]
    state["light"] = True
    watcher._poll()
    assert seen == [False, True]
    assert watcher.current_is_light() is True

    # Зонд current_is_light() задаёт базу: следующий опрос не дублирует применение.
    seen2: list[bool] = []
    watcher2 = SystemThemeWatcher(config.Config(), seen2.append)
    assert watcher2.current_is_light() is True
    watcher2._poll()
    assert seen2 == []
    state["light"] = False
    watcher2._poll()
    assert seen2 == [False]
