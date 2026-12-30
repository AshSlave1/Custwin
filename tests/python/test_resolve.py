"""Резолв пакета целиком: MockTransport вместо сети, кеш распаковки."""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import httpx
import pytest

from catalog.models import CatalogItem
from packages import resolve as resolve_mod
from packages.errors import PackageError
from packages.resolve import resolve_item

ZIP_URL = "https://example.invalid/wallpapers.zip"


def _png(width: int, height: int) -> bytes:
    import struct

    ihdr = struct.pack(">II", width, height) + b"\x08\x06\x00\x00\x00"
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _item(**kw: object) -> CatalogItem:
    base: dict[str, object] = dict(
        title="Обои: Космос", category="wallpaper", source_url="https://example.invalid/p",
        download_url=ZIP_URL,
    )
    base.update(kw)
    return CatalogItem(**base)  # type: ignore[arg-type]


def _transport(calls: list[str], body: bytes | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=body or b"", headers={"content-length": str(len(body or b""))})

    return httpx.MockTransport(handler)


def test_resolve_zip_end_to_end(tmp_path: Path) -> None:
    body = _zip_bytes({"readme.txt": b"hi", "img/wallpaper.png": _png(1920, 1080)})
    calls: list[str] = []
    item = _item()
    res = resolve_item(item, transport=_transport(calls, body), dest_root=tmp_path)
    assert res.category == "wallpaper"
    assert Path(res.payload["path"]).is_file()
    assert Path(res.payload["path"]).name == "wallpaper.png"
    assert res.source_dir.is_dir()
    assert calls == [ZIP_URL]
    assert any(f.suffix == ".png" for f in res.files)


def test_resolve_twice_uses_cache_no_second_request(tmp_path: Path) -> None:
    body = _zip_bytes({"wall.png": _png(100, 100)})
    calls: list[str] = []
    item = _item()
    resolve_item(item, transport=_transport(calls, body), dest_root=tmp_path)
    resolve_item(item, transport=_transport(calls, body), dest_root=tmp_path)
    assert len(calls) == 1


def test_resolve_without_download_url_fails() -> None:
    with pytest.raises(PackageError, match="нет ссылки"):
        resolve_item(_item(download_url=""))


def test_resolve_unsupported_category_fails() -> None:
    with pytest.raises(PackageError, match="нет парсера"):
        resolve_item(_item(category="taskbar"))


def test_resolve_empty_package_fails(tmp_path: Path) -> None:
    body = _zip_bytes({"notes.txt": b"nothing"})
    with pytest.raises(PackageError, match="нет файлов для категории"):
        resolve_item(_item(), transport=_transport([], body), dest_root=tmp_path)


def test_resolve_http_error_is_package_error(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    with pytest.raises(PackageError, match="HTTP 404"):
        resolve_item(_item(), transport=httpx.MockTransport(handler), dest_root=tmp_path)


def test_resolve_package_without_applicable_content_fails(tmp_path: Path) -> None:
    # .png есть (валидация категории пройдёт), но пустой payload не должен стать «успехом»
    body = _zip_bytes({"wall.webp": b""})
    with pytest.raises(PackageError, match="ничего применимого"):
        resolve_item(_item(), transport=_transport([], body), dest_root=tmp_path)


def test_resolve_zip_without_extension_in_path(tmp_path: Path) -> None:
    """Я.Диск: ссылка заканчивается хешем, имя файла — в ?filename=…zip."""
    body = _zip_bytes({"img/wallpaper.png": _png(1920, 1080)})
    url = "https://downloader.disk.yandex.ru/disk/abc123?filename=Wallpapers.zip"
    res = resolve_item(
        _item(download_url=url), transport=_transport([], body), dest_root=tmp_path
    )
    assert Path(res.payload["path"]).name == "wallpaper.png"


def test_package_dir_is_deterministic_by_url() -> None:
    a = resolve_mod.package_dir(_item(), Path("root"))
    b = resolve_mod.package_dir(_item(), Path("root"))
    c = resolve_mod.package_dir(_item(download_url="https://other/x.zip"), Path("root"))
    assert a == b
    assert a != c
    assert json.dumps(str(a))  # путь сериализуем (без кириллических ошибок)


def test_manifest_listed_files_are_relative(tmp_path: Path) -> None:
    body = _zip_bytes({"wall.png": _png(10, 10)})
    res = resolve_item(_item(), transport=_transport([], body), dest_root=tmp_path)
    manifest = json.loads((res.source_dir / resolve_mod.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["files"] == ["wall.png"]


def test_resolve_local_file_uses_no_network(tmp_path: Path) -> None:
    src = tmp_path / "my_wall.png"
    src.write_bytes(_png(800, 600))
    res = resolve_mod.resolve_local(src, "wallpaper", dest_root=tmp_path / "cache")
    assert res.category == "wallpaper"
    assert res.title == "my_wall.png"
    assert Path(res.payload["path"]).is_file()
    assert res.source_dir.is_relative_to(tmp_path / "cache")


def test_resolve_local_zip_extracts_and_validates(tmp_path: Path) -> None:
    src = tmp_path / "pack.zip"
    src.write_bytes(_zip_bytes({"img/wallpaper.png": _png(1920, 1080)}))
    res = resolve_mod.resolve_local(src, "wallpaper", dest_root=tmp_path / "cache")
    assert Path(res.payload["path"]).name == "wallpaper.png"


def test_resolve_local_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(PackageError, match="не найден"):
        resolve_mod.resolve_local(tmp_path / "nope.zip", "wallpaper", dest_root=tmp_path)


def test_resolve_local_unknown_category_raises(tmp_path: Path) -> None:
    src = tmp_path / "x.png"
    src.write_bytes(_png(10, 10))
    with pytest.raises(PackageError, match="нет парсера"):
        resolve_mod.resolve_local(src, "taskbar", dest_root=tmp_path)


def test_resolve_local_folder_copies_nested_files(tmp_path: Path) -> None:
    src = tmp_path / "theme_pack"
    (src / "sub").mkdir(parents=True)
    (src / "sub" / "wall.png").write_bytes(_png(100, 100))
    res = resolve_mod.resolve_local(src, "wallpaper", dest_root=tmp_path / "cache")
    assert any(f.name == "wall.png" for f in res.files)
