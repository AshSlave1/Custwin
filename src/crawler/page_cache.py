"""Кэш разобранного содержимого страниц обогащения (DeviantArt, форумы).

Обогащение открывает страницу работы/темы и вытаскивает оттуда download-ссылку,
превью и описание. Кэш помнит результат разбора по URL: если страница уже
читалась, повторное обновление не ходит в сеть, а при отказе сети/блоке
карточка не теряет уже известные поля (это не обход блокировок — кэш только
хранит то, что реально было прочитано раньше).

Файл: `%LOCALAPPDATA%/Veneer/page_cache.json`, `{url: {"ts": float, "data": {...}}}`.
Размер ограничен `MAX_ENTRIES`, записи старше `TTL_SEC` считаются протухшими.
"""
from __future__ import annotations

import json
import time
from typing import Any

from core import config

#: Сколько страниц храним (старые вытесняются).
MAX_ENTRIES = 300
#: Сколько живёт запись — 7 суток.
TTL_SEC = 7 * 24 * 3600


def cache_path() -> Any:
    """Файл кэша (функция, а не константа: тесты подменяют config.BASE_DIR)."""
    return config.BASE_DIR / "page_cache.json"


def _read_all() -> dict[str, Any]:
    try:
        raw = cache_path().read_text(encoding="utf-8")
    except (OSError, ValueError):
        return {}  # нет файла или не UTF-8 — кэш просто пустой
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _write_all(data: dict[str, Any]) -> None:
    path = cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass  # кэш — оптимизация; его отказ не должен ломать обновление


def read(url: str, *, now: float | None = None) -> dict[str, str] | None:
    """Разобранные поля страницы из кэша или None (нет/протухло/битое)."""
    if not url:
        return None
    entry = _read_all().get(url)
    if not isinstance(entry, dict):
        return None
    data = entry.get("data")
    ts = entry.get("ts")
    if not isinstance(data, dict) or not isinstance(ts, (int, float)) or isinstance(ts, bool):
        return None
    current = time.time() if now is None else now
    if current - ts > TTL_SEC:
        return None
    cleaned = {str(k): v for k, v in data.items() if isinstance(v, str) and v}
    return cleaned or None


def write(url: str, fields: dict[str, str], *, now: float | None = None) -> None:
    """Записать поля страницы (пустые значения не сохраняем)."""
    if not url:
        return
    cleaned = {str(k): v for k, v in fields.items() if isinstance(v, str) and v}
    if not cleaned:
        return
    store = _read_all()
    store[url] = {"ts": time.time() if now is None else now, "data": cleaned}
    if len(store) > MAX_ENTRIES:
        def _ts(item: tuple[str, Any]) -> float:
            value = item[1]
            ts = value.get("ts") if isinstance(value, dict) else 0.0
            return float(ts) if isinstance(ts, (int, float)) and not isinstance(ts, bool) else 0.0

        ordered = sorted(store.items(), key=_ts)
        store = dict(ordered[-MAX_ENTRIES:])
    _write_all(store)
