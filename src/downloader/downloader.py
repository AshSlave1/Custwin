"""Downloader: httpx-стриминг с прогрессом и докачкой (Range), SHA-256,
безопасная распаковка (zip-slip-защита + лимиты на бомбы) и валидация
содержимого архива по категориям.
"""
from __future__ import annotations

import hashlib
import zipfile
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import httpx

from core import config
from downloader.mirrors import mirror_urls

#: Лимиты защиты от zip-бомб (кастомизационные пакеты реально < 200 МБ).
MAX_TOTAL_UNCOMPRESSED = 2 * 1024 * 1024 * 1024  # 2 ГБ
MAX_ENTRIES = 10_000

#: Разрешённые расширения содержимого по категориям.
CATEGORY_WHITELIST: dict[str, frozenset[str]] = {
    "themes": frozenset({
        ".theme", ".themepack", ".deskthemepack", ".msstyles",
        ".png", ".jpg", ".ini", ".dll",
    }),
    "cursors": frozenset({".cur", ".ani", ".inf", ".ini", ".png"}),
    "sounds": frozenset({".wav"}),
    "icons": frozenset({".ico", ".ip", ".dll", ".png", ".inf"}),
    "wallpaper": frozenset({".png", ".jpg", ".jpeg", ".bmp", ".webp"}),
    "taskbar": frozenset({".reg", ".ini", ".png"}),
}


class DownloadError(RuntimeError):
    """Ошибка загрузки/валидации пакета."""


def verify_sha256(path: Path, expected: str) -> bool:
    """Проверить SHA-256 файла (пустой expected = проверку не заказывали)."""
    if not expected:
        return True
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().lower() == expected.lower().strip()


def _safe_filename(url: str) -> str:
    """Безопасное имя файла из URL: только basename, без разделителей и «..».

    Я.Диск отдаёт файл как `…/disk/<hash>?filename=Racy%20W10.zip` — в пути
    расширения нет, поэтому имя берём из параметра `filename`, если он есть.
    """
    parts = urlsplit(url)
    raw = unquote(parts.path.replace("\\", "/").rsplit("/", 1)[-1])
    if "." not in raw:
        names = parse_qs(parts.query).get("filename")
        if names and "." in names[0]:
            raw = names[0]
    name = Path(raw).name.strip()
    if not name or name in (".", "..") or any(c in name for c in ("/", "\\", ":")):
        return "package.bin"
    return name


def _shorten(name: str, limit: int = 180) -> str:
    """Обрезать слишком длинное имя файла, сохранив расширение (по нему `_unpack` понимает zip)."""
    if len(name) <= limit:
        return name
    stem, dot, suffix = name.rpartition(".")
    if not dot or not stem:
        return name[:limit]
    tail = "." + suffix
    if len(tail) >= limit:
        return name[:limit]
    return stem[: limit - len(tail)] + tail


async def download(
    client: httpx.AsyncClient,
    url: str,
    dest_dir: Path | None = None,
    *,
    expected_sha256: str = "",
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """Скачать файл с докачкой. Возвращает путь к готовому файлу.

    Докачка: если есть <имя>.part — шлём Range: bytes=<size>- и продолжаем.
    Контроль: SHA-256 при указанном expected_sha256, иначе по доверию к источнику
    (карточка без SHA явно помечается в UI: «хеш не предоставлен автором»).

    Если в config.json включены зеркала (`sources.mirrors_enabled`), при отказе
    первичного адреса пробуются резервные CDN для той же публичной ссылки
    GitHub (`downloader.mirrors`). Порядок: оригинал, затем зеркала.
    """
    dest_dir = dest_dir or config.DOWNLOADS_DIR
    dest_dir.mkdir(parents=True, exist_ok=True)
    fname = _shorten(_safe_filename(url))
    final = dest_dir / fname
    part = final.with_suffix(final.suffix + ".part")

    candidates = [url]
    sources_cfg = config.load().sources
    if getattr(sources_cfg, "mirrors_enabled", False):
        candidates.extend(mirror_urls(url, sources_cfg.mirrors))

    last_error: Exception | None = None
    for candidate in candidates:
        try:
            return await _download_one(
                client,
                candidate,
                part,
                final,
                expected_sha256=expected_sha256,
                progress_cb=progress_cb,
            )
        except (DownloadError, httpx.HTTPError) as e:
            last_error = e
            part.unlink(missing_ok=True)
            continue
    if isinstance(last_error, DownloadError):
        raise last_error
    raise DownloadError(f"не удалось скачать {url}: {last_error}")


async def _download_one(
    client: httpx.AsyncClient,
    url: str,
    part: Path,
    final: Path,
    *,
    expected_sha256: str = "",
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """Одна попытка скачивания одного адреса (оригинал или зеркало)."""
    resume_from = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={resume_from}-"} if resume_from else {}

    h = hashlib.sha256()
    # При докачке хеш считаем заново с начала файла — иначе некорректно.
    if resume_from:
        with part.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)

    try:
        async with client.stream("GET", url, headers=headers, timeout=30, follow_redirects=True) as r:
            if r.status_code not in (200, 206):
                raise DownloadError(f"HTTP {r.status_code} для {url}")
            if r.status_code == 200 and resume_from:
                resume_from = 0  # сервер не поддержал Range — начинаем заново
                h = hashlib.sha256()
            total = int(r.headers.get("content-length", 0)) + resume_from
            received = resume_from
            mode = "ab" if r.status_code == 206 else "wb"
            with part.open(mode) as f:
                async for chunk in r.aiter_bytes(chunk_size=1 << 16):
                    f.write(chunk)
                    h.update(chunk)
                    received += len(chunk)
                    if progress_cb:
                        progress_cb(received, total)
    except httpx.HTTPError:
        raise

    if expected_sha256 and h.hexdigest().lower() != expected_sha256.lower():
        part.unlink(missing_ok=True)
        raise DownloadError("SHA-256 не совпал с заявленным автором — файл отклонён")
    part.replace(final)
    return final


def safe_extract(zip_path: Path, dest: Path) -> list[Path]:
    """Распаковать zip БЕЗ zip-slip: каждый путь резолвится внутри dest,
    symlink-записи пропускаются (не создаются), абсолютные пути отклоняются.
    Лимиты: MAX_ENTRIES, MAX_TOTAL_UNCOMPRESSED. Возвращает список
    распакованных файлов.
    """
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []
    with zipfile.ZipFile(zip_path) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise DownloadError(f"архив содержит {len(infos)} записей (лимит {MAX_ENTRIES}) — отклонён")
        # Метаданные file_size могут быть занижены — дополнительно считаем реальные байты.
        declared = sum(i.file_size for i in infos)
        if declared > MAX_TOTAL_UNCOMPRESSED:
            raise DownloadError("архив превышает лимит распакованного размера — возможен zip-bomb")
        total = 0
        for info in infos:
            name = info.filename
            if name.startswith(("/", "\\")) or ".." in Path(name).parts:
                raise DownloadError(f"zip-slip: подозрительный путь в архиве: {name!r}")
            target = (dest / name).resolve()
            try:
                target.relative_to(dest)
            except ValueError as e:
                raise DownloadError(f"zip-slip: путь выходит за каталог: {name!r}") from e
            if info.create_system == 3 and (info.external_attr >> 28) == 0xA:
                continue  # symlink в пакете (курсоры XCursor и т.п.) — не создаём, пропускаем
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with zf.open(info) as src, target.open("wb") as dst:
                for chunk in iter(lambda: src.read(1 << 16), b""):
                    written += len(chunk)
                    if total + written > MAX_TOTAL_UNCOMPRESSED:
                        raise DownloadError(
                            "архив превышает лимит распакованного размера — возможен zip-bomb"
                        )
                    dst.write(chunk)
            total += written
            out.append(target)
    return out


def validate_package_contents(files: list[Path], category: str) -> tuple[bool, str]:
    """Проверка содержимого: в пакете должен быть ≥1 файл из whitelist категории.

    Возвращает (ok, причина). Честно помечает пустые/левые архивы.
    """
    allowed = CATEGORY_WHITELIST.get(category, frozenset())
    for f in files:
        if f.suffix.lower() in allowed:
            return (True, "")
    return (False, f"в архиве нет файлов для категории «{category}» (разрешены: {sorted(allowed)})")
