"""Запасные пути скачивания: зеркала CDN для GitHub и повтор Яндекса.

Без сети: httpx.MockTransport и подмена config.load.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from core import config
from downloader import downloader as dl
from downloader.mirrors import DEFAULT_MIRRORS, mirror_urls

GITHUB_ZIP = "https://github.com/owner/repo/releases/download/v1/Fluent.zip"


def test_mirrors_only_for_github_hosts() -> None:
    assert mirror_urls(GITHUB_ZIP) == [t.replace("{url}", GITHUB_ZIP) for t in DEFAULT_MIRRORS]
    # Произвольный хост и не веб-ссылки не проксируем.
    assert mirror_urls("https://example.com/file.zip") == []
    assert mirror_urls("ftp://github.com/x.zip") == []
    assert mirror_urls("") == []
    # Превью GitHub-карточек — тоже публичный ассет GitHub.
    og = "https://opengraph.githubassets.com/1/owner/repo"
    assert mirror_urls(og) == [t.replace("{url}", og) for t in DEFAULT_MIRRORS]


def test_mirrors_dedupe_and_skip_templates_without_placeholder() -> None:
    urls = mirror_urls(
        GITHUB_ZIP, ["https://m.example/{url}", "https://bad.example/", "https://m.example/{url}"]
    )
    assert urls == ["https://m.example/" + GITHUB_ZIP]
    # Битые элементы пользовательского списка (не строки) не роняют функцию.
    bad = ["https://m.example/{url}", 42, None]  # type: ignore[list-item]
    assert mirror_urls(GITHUB_ZIP, bad) == ["https://m.example/" + GITHUB_ZIP]


def _client(responses: dict[str, httpx.Response]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return responses.get(str(request.url), httpx.Response(404))

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_download_falls_back_to_mirror_when_enabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mirror = "https://mirror.example/" + GITHUB_ZIP
    cfg = config.Config(
        sources=config.SourcesConfig(mirrors_enabled=True, mirrors=["https://mirror.example/{url}"])
    )
    monkeypatch.setattr(config, "load", lambda: cfg)
    client = _client({mirror: httpx.Response(200, content=b"PK-data")})

    out = asyncio.run(dl.download(client, GITHUB_ZIP, tmp_path))
    assert out.read_bytes() == b"PK-data"
    assert (tmp_path / "Fluent.zip").exists()


def test_download_does_not_try_mirrors_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = config.Config()  # mirrors_enabled=False
    monkeypatch.setattr(config, "load", lambda: cfg)
    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url))
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(dl.DownloadError):
        asyncio.run(dl.download(client, GITHUB_ZIP, tmp_path))
    # Никаких зеркал — только исходный адрес.
    assert hits == [GITHUB_ZIP]


def test_download_uses_original_first_when_both_alive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = config.Config(
        sources=config.SourcesConfig(mirrors_enabled=True, mirrors=["https://mirror.example/{url}"])
    )
    monkeypatch.setattr(config, "load", lambda: cfg)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=b"ok")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    asyncio.run(dl.download(client, GITHUB_ZIP, tmp_path))
    assert seen == [GITHUB_ZIP]  # до зеркала не дошли


def test_download_rejects_bad_sha_even_from_mirror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mirror = "https://mirror.example/" + GITHUB_ZIP
    cfg = config.Config(
        sources=config.SourcesConfig(mirrors_enabled=True, mirrors=["https://mirror.example/{url}"])
    )
    monkeypatch.setattr(config, "load", lambda: cfg)
    client = _client({mirror: httpx.Response(200, content=b"bad")})

    with pytest.raises(dl.DownloadError, match="SHA-256"):
        asyncio.run(dl.download(client, GITHUB_ZIP, tmp_path, expected_sha256="deadbeef"))
    assert not (tmp_path / "Fluent.zip").exists()


def test_yandex_download_url_retries_once_on_5xx() -> None:
    from crawler.yandex_disk import YandexDiskCrawler

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if len(calls) == 1:
            return httpx.Response(503, text="{}")
        return httpx.Response(
            200, json={"href": "https://downloader.disk.yandex.ru/disk/x/file.zip"}
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    url = asyncio.run(
        YandexDiskCrawler._resolve_file_url(client, "https://yadi.sk/d/key", "theme.zip")
    )
    assert url == "https://downloader.disk.yandex.ru/disk/x/file.zip"
    assert len(calls) == 2

    # 404 — не повторяем: файла нет, это не сбой сети.
    calls.clear()

    def handler_404(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(404, text="{}")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler_404))
    gone = asyncio.run(
        YandexDiskCrawler._resolve_file_url(client, "https://yadi.sk/d/key", "gone.zip")
    )
    assert gone == ""
    assert len(calls) == 1
