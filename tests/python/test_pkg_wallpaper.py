"""Парсер обоев: выбор картинки по имени/размеру, без сети."""
from __future__ import annotations

import struct
from pathlib import Path

from catalog.models import CatalogItem
from packages.formats import wallpaper


def _item() -> CatalogItem:
    return CatalogItem(title="T", category="wallpaper", source_url="u", download_url="d")


def _png(path: Path, width: int, height: int) -> Path:
    ihdr = struct.pack(">II", width, height) + b"\x08\x06\x00\x00\x00"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(wallpaper.PNG_SIG + struct.pack(">I", 13) + b"IHDR" + ihdr)
    return path


def _jpeg(path: Path, width: int, height: int) -> Path:
    # SOI + APP0 (пустой) + SOF0 с размерами + EOI
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0 = b"\xff\xc0" + struct.pack(">H", 11) + b"\x08" + struct.pack(">HH", height, width) + b"\x01"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xff\xd8" + app0 + sof0 + b"\xff\xd9")
    return path


def test_image_size_png_and_jpeg(tmp_path: Path) -> None:
    assert wallpaper.image_size(_png(tmp_path / "a.png", 1920, 1080)) == (1920, 1080)
    assert wallpaper.image_size(_jpeg(tmp_path / "a.jpg", 2560, 1440)) == (2560, 1440)
    assert wallpaper.image_size(tmp_path / "missing.png") is None


def test_name_priority_beats_area(tmp_path: Path) -> None:
    big = _png(tmp_path / "other.png", 3840, 2160)
    named = _png(tmp_path / "MyWallpaper.png", 800, 600)
    payload, warnings = wallpaper.build(tmp_path, [big, named], _item())
    assert payload["path"] == str(named)
    assert payload["style"] == "fill"
    assert any("изображений" in w for w in warnings)


def test_largest_area_wins_without_name(tmp_path: Path) -> None:
    small = _png(tmp_path / "s.png", 800, 600)
    large = _jpeg(tmp_path / "l.jpg", 2560, 1440)
    payload, _ = wallpaper.build(tmp_path, [small, large], _item())
    assert payload["path"] == str(large)


def test_no_images_returns_empty_payload(tmp_path: Path) -> None:
    txt = tmp_path / "readme.txt"
    txt.write_text("hi", encoding="utf-8")
    payload, warnings = wallpaper.build(tmp_path, [txt], _item())
    assert payload == {}
    assert warnings == []


def test_unknown_format_falls_back_to_file_size_with_warning(tmp_path: Path) -> None:
    a = tmp_path / "a.webp"
    b = tmp_path / "b.webp"
    a.write_bytes(b"x" * 10)
    b.write_bytes(b"x" * 100)
    payload, warnings = wallpaper.build(tmp_path, [a, b], _item())
    assert payload["path"] == str(b)
    assert any("без чтения размера" in w for w in warnings)
