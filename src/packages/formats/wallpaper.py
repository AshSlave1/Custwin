"""Обои: выбрать изображение из пакета → payload для apply_wallpaper.

Правило выбора (никакого «угадывания успеха»):
1. файл, в имени которого есть `wallpaper`/`wall`/`background`/`desktop` — приоритет;
2. иначе — самое крупное по площади изображение (заголовок PNG/JPEG/BMP);
   если размеры прочитать не удалось — по размеру файла в байтах;
3. несколько кандидатов равного ранга → первый по алфавиту + warning.
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

from catalog.models import CatalogItem

IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".webp"})
PRIORITY_WORDS = ("wallpaper", "wall", "background", "desktop")

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _png_size(data: bytes) -> tuple[int, int] | None:
    """Размер из IHDR: ширина и высота — big-endian u32 после подписи."""
    if len(data) < 24 or not data.startswith(PNG_SIG):
        return None
    width, height = struct.unpack(">II", data[16:24])
    return (width, height)


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    """Пробегаем маркеры SOF0..SOF15 и берём высоту/ширину."""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[i + 5 : i + 9])
            return (width, height)
        i += 2 + seg_len
    return None


def _bmp_size(data: bytes) -> tuple[int, int] | None:
    """BITMAPINFOHEADER: ширина/высота — little-endian i32 от смещения 18."""
    if len(data) < 26 or data[:2] != b"BM":
        return None
    width, height = struct.unpack("<ii", data[18:26])
    return (abs(width), abs(height))


def image_size(path: Path) -> tuple[int, int] | None:
    """Размер изображения по заголовку (без Pillow). None — формат не распознан."""
    try:
        with path.open("rb") as f:
            head = f.read(4096)
    except OSError:
        return None
    if head.startswith(PNG_SIG):
        return _png_size(head)
    if head[:2] == b"\xff\xd8":
        return _jpeg_size(head)
    if head[:2] == b"BM":
        return _bmp_size(head)
    return None


def _non_empty(path: Path) -> bool:
    """Пустой файл применять бессмысленно — считаем его отсутствующим."""
    try:
        return path.stat().st_size > 0
    except OSError:
        return False


def _rank(path: Path) -> tuple[int, int]:
    """Ключ сортировки: (приоритет по имени, площадь в пикселях или байты)."""
    name = path.name.lower()
    named = 1 if any(word in name for word in PRIORITY_WORDS) else 0
    size = image_size(path)
    area = size[0] * size[1] if size else 0
    if area == 0:
        try:
            area = path.stat().st_size
        except OSError:
            area = 0
    return (named, area)


def build(source_dir: Path, files: list[Path], item: CatalogItem) -> tuple[dict[str, Any], list[str]]:
    """Выбрать обои из распакованного пакета."""
    warnings: list[str] = []
    images = [f for f in files if f.suffix.lower() in IMAGE_EXTS and _non_empty(f)]
    if not images:
        return ({}, [])  # resolve_item превратит это в честный PackageError

    images.sort(key=lambda p: (_rank(p), p.name.lower()), reverse=True)
    best = images[0]
    if len(images) > 1:
        warnings.append(
            f"в пакете {len(images)} изображений — применено «{best.name}» (выбрано по имени/размеру)"
        )
    if image_size(best) is None:
        warnings.append(f"формат «{best.suffix}» без чтения размера — выбрано по размеру файла")
    return ({"path": str(best), "style": "fill"}, warnings)
