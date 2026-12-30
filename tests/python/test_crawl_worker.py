"""`CrawlWorker._crawl`: ненастроенные источники пропускаются честно, с заметкой."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from assets import strings
from availability.checker import SourceStatus
from catalog.db import CatalogDb
from core import config


def _statuses(names: list[str]) -> dict[str, SourceStatus]:
    return {
        n: SourceStatus(
            name=n, available=(n in {"github", "wincustomize", "yandex_disk", "deviantart"}),
            latency_ms=10 if n in {"github", "wincustomize", "yandex_disk", "deviantart"} else -1,
            checked_at=0.0,
            note="" if n in {"github", "wincustomize", "yandex_disk", "deviantart"} else "нет сети",
        )
        for n in names
    }


def test_unconfigured_sources_are_skipped_with_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ui import main_window as mw

    cfg = config.Config()  # пустые каналы/VK/секции форумов
    monkeypatch.setattr(config, "load", lambda: cfg)
    monkeypatch.setattr(
        mw, "check_sources", lambda sources, timeouts=None: _async_return(_statuses(list(sources)))
    )

    class _StubCrawler:
        name = "github"
        ping_url = "https://example.test"
        is_configured = True

        async def fetch_items(self, client):  # type: ignore[no-untyped-def]
            return []

    monkeypatch.setattr(mw, "build_crawlers", lambda c: [_StubCrawler()])
    monkeypatch.setattr(mw, "missing_settings", lambda c: {"vk": ("vk_group", "vk_token")})

    report = asyncio.run(mw.CrawlWorker(tmp_path / "c.sqlite3")._crawl())
    assert report["vk"] == -1
    assert report["github"] == 0

    db = CatalogDb(tmp_path / "c.sqlite3")
    statuses = db.source_statuses()
    assert statuses["vk"]["available"] == 0
    assert statuses["vk"]["latency_ms"] == -1
    assert "vk_group" in str(statuses["vk"]["note"])
    assert "vk_token" in str(statuses["vk"]["note"])
    db.close()


def test_skipped_note_is_localised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ui import main_window as mw

    monkeypatch.setattr(config, "load", lambda: config.Config())
    monkeypatch.setattr(
        mw, "check_sources", lambda sources, timeouts=None: _async_return(_statuses(list(sources)))
    )
    monkeypatch.setattr(mw, "build_crawlers", lambda c: [])
    monkeypatch.setattr(mw, "missing_settings", lambda c: {"telegram": ("telegram_channels",)})
    strings.set_language("en")
    try:
        asyncio.run(mw.CrawlWorker(tmp_path / "c.sqlite3")._crawl())
        db = CatalogDb(tmp_path / "c.sqlite3")
        note = str(db.source_statuses()["telegram"]["note"])
        assert note.startswith("the source is not configured")
        db.close()
    finally:
        strings.set_language("ru")


async def _async_return(value):  # type: ignore[no-untyped-def]
    return value
