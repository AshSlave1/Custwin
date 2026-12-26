"""Автообновление: semver, разбор релиза, выбор ассета, проверка SHA-256.

Сеть не трогаем: `httpx.MockTransport` отдаёт заранее 준 JSON и байты.
Проверяем как счастливый путь, так и честные отказы (нет хеша, хеш не
совпал, мусорный тег релиза).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from assets import strings
from core import updater


@pytest.mark.parametrize(
    ("candidate", "current", "expected"),
    [
        ("0.2.0", "0.1.0", True),
        ("v0.2.0", "0.1.0", True),
        ("0.10.0", "0.9.0", True),
        ("0.1.1", "0.1.0", True),
        ("0.2.0", "0.2.0", False),
        ("0.1.0", "0.2.0", False),
        ("0.2.0-beta", "0.2.0", False),
        ("garbage", "0.1.0", False),
        ("0.2.0", "garbage", False),
    ],
)
def test_is_newer(candidate: str, current: str, expected: bool) -> None:
    assert updater.is_newer(candidate, current) is expected


def test_parse_version_variants() -> None:
    assert updater.parse_version("v0.2.0") == (0, 2, 0)
    assert updater.parse_version("1.10.3-rc1") == (1, 10, 3)
    assert updater.parse_version("0.2") is None


def _payload(tag: str = "v0.2.0", digest: str = "sha256:" + "a" * 64) -> dict:
    return {
        "tag_name": tag,
        "body": "Release notes body",
        "html_url": "https://github.com/AshSlave1/Veneer/releases/tag/v0.2.0",
        "assets": [
            {
                "name": "Veneer-v0.2.0-win-x64.zip",
                "browser_download_url": "https://example.invalid/zip",
                "size": 10,
                "digest": "sha256:" + "b" * 64,
            },
            {
                "name": "Veneer-0.2.0-win-x64-setup.exe",
                "browser_download_url": "https://example.invalid/setup.exe",
                "size": 11,
                "digest": digest,
            },
            {
                "name": "Veneer-0.2.0-win-x86-setup.exe",
                "browser_download_url": "https://example.invalid/setup-x86.exe",
                "size": 12,
                "digest": digest,
            },
        ],
    }


def test_parse_release_picks_setup_asset_by_arch() -> None:
    rel = updater.parse_release(_payload())
    assert rel.version == "0.2.0"
    assert rel.notes == "Release notes body"
    x64 = rel.setup_asset("x64")
    assert x64 is not None and x64.name == "Veneer-0.2.0-win-x64-setup.exe"
    x86 = rel.setup_asset("x86")
    assert x86 is not None and x86.name == "Veneer-0.2.0-win-x86-setup.exe"
    assert rel.setup_asset("arm64") is None


def test_parse_release_rejects_garbage_tag() -> None:
    with pytest.raises(updater.UpdateError):
        updater.parse_release(_payload(tag="nightly"))


def test_check_latest_uses_release_endpoint() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json=_payload())

    rel = updater.check_latest(transport=httpx.MockTransport(handler))
    assert rel.version == "0.2.0"
    assert seen == ["https://api.github.com/repos/AshSlave1/Veneer/releases/latest"]


def test_check_latest_maps_errors() -> None:
    def not_found(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    with pytest.raises(updater.UpdateError, match="релизов"):
        updater.check_latest(transport=httpx.MockTransport(not_found))

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    with pytest.raises(updater.UpdateError, match="связи"):
        updater.check_latest(transport=httpx.MockTransport(boom))


def test_download_verifies_sha256(tmp_path: Path) -> None:
    body = b"installer-bytes"
    asset = updater.Asset(
        name="Veneer-0.2.0-win-x64-setup.exe",
        url="https://example.invalid/setup.exe",
        size=len(body),
        digest="sha256:" + hashlib.sha256(body).hexdigest(),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body, headers={"Content-Length": str(len(body))})

    seen: list[tuple[int, int]] = []
    dest = tmp_path / asset.name
    out = updater.download(
        asset,
        dest,
        transport=httpx.MockTransport(handler),
        progress=lambda done, total: seen.append((done, total)),
    )
    assert out == dest
    assert dest.read_bytes() == body
    assert seen and seen[0][1] == len(body)


def test_download_rejects_missing_digest(tmp_path: Path) -> None:
    asset = updater.Asset(name="a.exe", url="https://example.invalid/a.exe", digest="")
    with pytest.raises(updater.UpdateError, match="SHA-256"):
        updater.download(asset, tmp_path / "a.exe")


def test_download_rejects_mismatched_sha256_and_removes_file(tmp_path: Path) -> None:
    body = b"tampered"
    asset = updater.Asset(
        name="a.exe",
        url="https://example.invalid/a.exe",
        size=len(body),
        digest="sha256:" + "0" * 64,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    dest = tmp_path / "a.exe"
    with pytest.raises(updater.UpdateError, match="SHA-256"):
        updater.download(asset, dest, transport=httpx.MockTransport(handler))
    assert not dest.exists()
    assert not dest.with_suffix(dest.suffix + ".part").exists()


def test_repo_matches_strings() -> None:
    assert updater.DEFAULT_REPO == strings.APP_REPO
    assert updater.DEFAULT_REPO.count("/") == 1
    assert json.dumps(updater.DEFAULT_REPO)
