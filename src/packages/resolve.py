"""Резолв карточки каталога в готовый к применению payload.

Конвейер: download_url → скачивание (httpx, с докачкой) → безопасная распаковка
→ валидация по категории → формат-парсер → ResolvedPackage для ядра.

Кеш: каталог пакета = DOWNLOADS_DIR/<slug>-<sha1(url)[:8]>. Внутри — `.files.json`
со списком распакованного; повторный resolve с тем же URL не ходит в сеть.

Честность: пустой payload невозможен — если применить нечего, это PackageError
с текстом для пользователя, а не «успех без изменений».
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from assets import strings
from catalog.models import CatalogItem
from core import config
from downloader.downloader import DownloadError, download, safe_extract, validate_package_contents
from packages.errors import PackageError

from .formats import cursors, icons, sounds, themes, wallpaper

#: Тип callback'а прогресса: человеческий текст («Скачивание…», «Распаковка…»).
ProgressFn = Callable[[str], None]

MANIFEST_NAME = ".files.json"


@dataclass(frozen=True)
class ResolvedPackage:
    """Разобранный пакет, готовый к передаче в ядро."""

    category: str
    title: str
    payload: dict[str, Any]
    files: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    source_dir: Path = field(default_factory=Path)
    #: Пакет содержит только .msstyles — стиль применится через хук темы;
    #: флаг нужен проверке совместимости и UI.
    is_msstyles: bool = False


#: Реестр парсеров: категория каталога → builder. Категорий без парсера нет в M1.
BUILDERS: dict[str, Any] = {
    "cursors": cursors.build,
    "icons": icons.build,
    "sounds": sounds.build,
    "wallpaper": wallpaper.build,
    "themes": themes.build,
}


def _slug(text: str, limit: int = 60) -> str:
    """Безопасное имя каталога: только буквы/цифры/-/_, иначе «package»."""
    cleaned = "".join(c if (c.isalnum() or c in "-_") else "-" for c in text.strip())
    cleaned = "-".join(part for part in cleaned.split("-") if part)
    return cleaned[:limit] or "package"


def package_dir(item: CatalogItem, dest_root: Path | None = None) -> Path:
    """Каталог пакета в кеше загрузок (детерминирован по URL)."""
    root = dest_root or config.DOWNLOADS_DIR
    digest = hashlib.sha1(item.download_url.encode("utf-8")).hexdigest()[:8]
    return root / f"{_slug(item.title)}-{digest}"


def _read_manifest(pkg_dir: Path) -> list[Path] | None:
    """Файлы из кеша, если манифест есть и все файлы на месте."""
    manifest = pkg_dir / MANIFEST_NAME
    if not manifest.is_file():
        return None
    try:
        raw = json.loads(manifest.read_text(encoding="utf-8"))
        files = [pkg_dir / str(rel) for rel in raw["files"]]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return files if files and all(f.is_file() for f in files) else None


def _write_manifest(pkg_dir: Path, files: list[Path]) -> None:
    rel = sorted(str(f.relative_to(pkg_dir)).replace("\\", "/") for f in files)
    (pkg_dir / MANIFEST_NAME).write_text(
        json.dumps({"files": rel}, ensure_ascii=False, indent=2), encoding="utf-8"
    )


async def _fetch(
    url: str,
    pkg_dir: Path,
    transport: httpx.AsyncBaseTransport | None,
    progress: ProgressFn | None,
    cancel: threading.Event | None,
) -> Path:
    """Скачать файл во временный подкаталог пакета."""
    staging = pkg_dir / "_download"

    def on_bytes(done: int, total: int) -> None:
        if cancel is not None and cancel.is_set():
            raise DownloadError("загрузка отменена пользователем")
        if progress is None:
            return
        if total > 0:
            pct = int(done * 100 / total)
            progress(f"{strings.PIPELINE_DOWNLOAD_PREFIX}{pct}%")
        else:
            progress(f"{strings.PIPELINE_DOWNLOAD_PREFIX}{done // 1024}{strings.PIPELINE_DOWNLOAD_KB}")

    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        return await download(client, url, staging, progress_cb=on_bytes)


def _unpack(archive: Path, pkg_dir: Path) -> list[Path]:
    """Распаковать zip рядом с архивом; прочие файлы используются как есть.

    Zip определяем и по содержимому: у ссылок Я.Диска путь заканчивается
    хешем без расширения, а имя файла приходит в параметре `filename`.
    """
    if archive.suffix.lower() == ".zip" or zipfile.is_zipfile(archive):
        files = safe_extract(archive, pkg_dir)
        archive.unlink(missing_ok=True)
        return files
    return [archive]


def resolve_item(
    item: CatalogItem,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    progress: ProgressFn | None = None,
    cancel: threading.Event | None = None,
    dest_root: Path | None = None,
) -> ResolvedPackage:
    """Полный конвейер: карточка → скачивание → распаковка → payload.

    transport: подмена сети в тестах (httpx.MockTransport).
    cancel: флаг отмены; проверяется на каждом чанке загрузки.
    """
    if not item.download_url:
        raise PackageError("у карточки нет ссылки на скачивание — применить нечего")
    builder = BUILDERS.get(item.category)
    if builder is None:
        raise PackageError(f"для категории «{item.category}» ещё нет парсера пакетов")

    pkg_dir = package_dir(item, dest_root)
    files = _read_manifest(pkg_dir)

    if files is None:
        pkg_dir.mkdir(parents=True, exist_ok=True)
        if progress is not None:
            progress(strings.PIPELINE_PREPARE)
        try:
            archive = asyncio.run(_fetch(item.download_url, pkg_dir, transport, progress, cancel))
        except DownloadError as e:
            raise PackageError(str(e)) from e
        except httpx.HTTPError as e:
            raise PackageError(f"сеть недоступна: {e}") from e
        if progress is not None:
            progress(strings.PIPELINE_UNPACK)
        try:
            files = _unpack(archive, pkg_dir)
            ok, reason = validate_package_contents(files, item.category)
        except DownloadError as e:
            raise PackageError(str(e)) from e
        if not ok:
            raise PackageError(reason)
        _write_manifest(pkg_dir, files)

    if progress is not None:
        progress(strings.PIPELINE_PARSE)
    payload, warnings = builder(pkg_dir, files, item)
    if not payload:
        hint = " ".join(strings.kernel_message(warning) for warning in warnings) if warnings else ""
        raise PackageError(
            strings.kernel_message("в пакете не нашлось ничего применимого для этой категории")
            + (f". {hint}" if hint else "")
        )

    # Признак «только .msstyles»: оркестратор его читает и передаёт в ядро
    # отдельным путём (apply_unsigned_msstyles через хук темы), а не ключом payload.
    is_msstyles = bool(payload.pop("is_msstyles", False))

    return ResolvedPackage(
        category=item.category,
        title=item.title,
        payload=payload,
        files=files,
        warnings=warnings,
        source_dir=pkg_dir,
        is_msstyles=is_msstyles,
    )


def resolve_local(
    path: Path | str,
    category: str,
    title: str | None = None,
    *,
    dest_root: Path | None = None,
    progress: ProgressFn | None = None,
) -> ResolvedPackage:
    """Установка из локального файла/папки: без сети, тот же разбор и валидация.

    Zip распаковывается в кеш пакета, файл/папка используются как есть.
    Категория выбирается вызывающим (кнопка «Из файла» спрашивает её в UI).
    """
    src = Path(path)
    if not src.exists():
        raise PackageError(strings.kernel_message("файл не найден"))
    if category not in BUILDERS:
        raise PackageError(f"для категории «{category}» ещё нет парсера пакетов")
    if progress is not None:
        progress(strings.PIPELINE_UNPACK)
    name = title or src.name
    item = CatalogItem(
        title=name,
        category=category,
        source_url="",
        download_url="",
    )
    pkg_dir = package_dir(
        CatalogItem(title=name, category=category, source_url="", download_url=f"local:{src.as_posix()}"),
        dest_root,
    )
    if pkg_dir.exists():
        for stale in pkg_dir.iterdir():
            if stale.is_file():
                stale.unlink(missing_ok=True)
            else:
                import shutil

                shutil.rmtree(stale, ignore_errors=True)
    pkg_dir.mkdir(parents=True, exist_ok=True)

    if src.is_dir():
        files = _copy_into(src, pkg_dir)
    elif src.suffix.lower() == ".zip" or zipfile.is_zipfile(src):
        files = safe_extract(src, pkg_dir)
    else:
        files = _copy_into(src.parent, pkg_dir, only=src)

    ok, reason = validate_package_contents(files, category)
    if not ok:
        raise PackageError(reason)
    _write_manifest(pkg_dir, files)

    if progress is not None:
        progress(strings.PIPELINE_PARSE)
    builder = BUILDERS[category]
    payload, warnings = builder(pkg_dir, files, item)
    if not payload:
        hint = " ".join(strings.kernel_message(warning) for warning in warnings) if warnings else ""
        raise PackageError(
            strings.kernel_message("в пакете не нашлось ничего применимого для этой категории")
            + (f". {hint}" if hint else "")
        )
    is_msstyles = bool(payload.pop("is_msstyles", False))
    return ResolvedPackage(
        category=category,
        title=name,
        payload=payload,
        files=files,
        warnings=warnings,
        source_dir=pkg_dir,
        is_msstyles=is_msstyles,
    )


def _copy_into(src_dir: Path, pkg_dir: Path, *, only: Path | None = None) -> list[Path]:
    """Скопировать файлы источника в кеш пакета (папка или один файл)."""
    import shutil

    copied: list[Path] = []
    candidates = [only] if only is not None else [p for p in src_dir.rglob("*") if p.is_file()]
    for source in candidates:
        if not source.is_file():
            continue
        rel = source.name if only is not None else source.relative_to(src_dir)
        target = pkg_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.resolve() != target.resolve():
            shutil.copy2(source, target)
        copied.append(target)
    return copied
