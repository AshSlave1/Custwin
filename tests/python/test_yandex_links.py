"""Яндекс.Диск: публичная ссылка на файл и папка (без сети, MockTransport)."""
from __future__ import annotations

import asyncio
import json

import httpx

from crawler.yandex_disk import YandexDiskCrawler, parse_public_folder

FOLDER = "https://yadi.sk/d/folderKey"
FILE_LINK = "https://yadi.sk/d/fileKey"
HREF = "https://downloader.disk.yandex.ru/disk/abc/file.zip"

FILE_JSON = json.dumps(
    {"type": "file", "name": "Racy W10.zip", "public_url": FILE_LINK}
)
DIR_JSON = json.dumps(
    {
        "type": "dir",
        "name": "winstyle",
        "public_url": FILE_LINK,
        "_embedded": {
            "items": [
                {"type": "file", "name": "uib2t103.zip"},
                {"type": "dir", "name": "winresources"},
                {"type": "file", "name": "notes.txt"},
            ]
        },
    }
)


def _client(
    routes: dict[tuple[str | None, str | None], httpx.Response],
) -> httpx.AsyncClient:
    """routes: (public_key, path) → ответ (path=None — параметра нет)."""

    def handler(request: httpx.Request) -> httpx.Response:
        key = (request.url.params.get("public_key"), request.url.params.get("path"))
        return routes.get(key, httpx.Response(404, text="{}"))

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_public_file_link_has_no_download_url_until_resolved() -> None:
    items = parse_public_folder(FILE_JSON, FILE_LINK)
    assert [i.title for i in items] == ["Racy W10.zip"]
    assert items[0].download_url == ""  # страница файла — не сам файл


def test_public_file_link_resolves_without_path() -> None:
    routes = {(FILE_LINK, None): httpx.Response(200, json={"href": HREF})}
    url = asyncio.run(YandexDiskCrawler._resolve_file_url(_client(routes), FILE_LINK, None))
    assert url == HREF


def test_folder_file_resolves_with_path_and_404_gives_empty() -> None:
    ok = {(FOLDER, "/uib2t103.zip"): httpx.Response(200, json={"href": HREF})}
    url = asyncio.run(YandexDiskCrawler._resolve_file_url(_client(ok), FOLDER, "uib2t103.zip"))
    assert url == HREF

    gone = asyncio.run(YandexDiskCrawler._resolve_file_url(_client({}), FOLDER, "old.zip"))
    assert gone == ""  # не подставляем ссылку на папку вместо файла


def test_dir_parse_skips_non_package_entries() -> None:
    items = parse_public_folder(DIR_JSON, FOLDER)
    assert [(i.title, i.category) for i in items] == [("uib2t103.zip", "themes")]
    assert items[0].download_url == ""
