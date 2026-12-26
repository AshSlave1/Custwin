"""SQLite-каталог.

Выбор sqlite3 (stdlib) вместо SQLAlchemy обоснован: каталог — одна таблица
с ~10^4 строк, запросы — поиск LIKE + фильтры; ORM добавила бы зависимость
и миграции без какой-либо выгоды. WAL-режим включён для конкурентного чтения
(UI-поток + поток краулера).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from catalog.models import CatalogItem
from core import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    title         TEXT NOT NULL,
    category      TEXT NOT NULL,
    source        TEXT NOT NULL DEFAULT '',
    source_url    TEXT NOT NULL,
    download_url  TEXT NOT NULL DEFAULT '',
    preview_url   TEXT NOT NULL DEFAULT '',
    description   TEXT NOT NULL DEFAULT '',
    os_target     TEXT NOT NULL DEFAULT 'unknown',
    version       TEXT NOT NULL DEFAULT '',
    author        TEXT NOT NULL DEFAULT '',
    license       TEXT NOT NULL DEFAULT '',
    rating        REAL NOT NULL DEFAULT 0,
    added_at      REAL NOT NULL,
    source_status TEXT NOT NULL DEFAULT 'ok',
    UNIQUE (source_url)
);
CREATE INDEX IF NOT EXISTS idx_items_category ON items (category);
CREATE INDEX IF NOT EXISTS idx_items_source ON items (source);

CREATE TABLE IF NOT EXISTS sources (
    name      TEXT PRIMARY KEY,
    available INTEGER NOT NULL DEFAULT 1,
    latency_ms INTEGER NOT NULL DEFAULT -1,
    checked_at REAL NOT NULL DEFAULT 0,
    note      TEXT NOT NULL DEFAULT ''
);
"""


class CatalogDb:
    """Обёртка соединения (одно соединение на объект; WAL)."""

    def __init__(self, path: Path | None = None) -> None:
        config.ensure_dirs()
        self._conn = sqlite3.connect(str(path or config.DB_PATH))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_SCHEMA)
        # Миграция для БД, созданных до добавления description.
        cols = {row["name"] for row in self._conn.execute("PRAGMA table_info(items)")}
        if "description" not in cols:
            self._conn.execute("ALTER TABLE items ADD COLUMN description TEXT NOT NULL DEFAULT ''")
        # Старые версии краулера GitHub писали в download_url ссылку на README.md —
        # это не пакет: обнуляем, чтобы карточка честно стала неактивной.
        self._conn.execute(
            "UPDATE items SET download_url = '' WHERE lower(download_url) LIKE '%/readme.md'"
        )
        self._conn.commit()

    def close(self) -> None:
        """Закрыть соединение."""
        self._conn.close()

    # ── элементы ────────────────────────────────────────────────────────────
    def upsert_items(self, items: list[CatalogItem]) -> int:
        """Вставить/обновить карточки; дубли по source_url — обновление. Возвращает число записей."""
        sql = """
        INSERT INTO items (title, category, source, source_url, download_url, preview_url,
                           description, os_target, version, author, license, rating, added_at,
                           source_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (source_url) DO UPDATE SET
            title = excluded.title,
            download_url = excluded.download_url,
            preview_url = excluded.preview_url,
            description = excluded.description,
            os_target = excluded.os_target,
            rating = excluded.rating,
            source_status = excluded.source_status
        """
        rows = [
            (
                i.title, i.category, i.source, i.source_url, i.download_url, i.preview_url,
                i.description, i.os_target, i.version, i.author, i.license, i.rating,
                i.added_at, i.source_status,
            )
            for i in items
        ]
        with self._conn:
            self._conn.executemany(sql, rows)
        return len(rows)

    def query(
        self,
        category: str | None = None,
        search: str = "",
        only_available: bool = False,
        limit: int = 500,
    ) -> list[CatalogItem]:
        """Поиск карточек с фильтром по вкладке и тексту."""
        sql = "SELECT * FROM items WHERE 1=1"
        args: list[object] = []
        if category:
            sql += " AND category = ?"
            args.append(category)
        if search:
            sql += " AND (title LIKE ? OR author LIKE ?)"
            args += [f"%{search}%", f"%{search}%"]
        if only_available:
            sql += " AND source_status = 'ok'"
        sql += " ORDER BY rating DESC, added_at DESC LIMIT ?"
        args.append(limit)
        cur = self._conn.execute(sql, args)
        return [self._row_to_item(r) for r in cur.fetchall()]

    def stats(self) -> dict[str, int]:
        """Количество карточек по категориям (для бейджей вкладок)."""
        cur = self._conn.execute("SELECT category, COUNT(*) c FROM items GROUP BY category")
        return {row["category"]: row["c"] for row in cur.fetchall()}

    @staticmethod
    def _row_to_item(r: sqlite3.Row) -> CatalogItem:
        return CatalogItem(
            id=r["id"],
            title=r["title"],
            category=r["category"],
            source=r["source"],
            source_url=r["source_url"],
            download_url=r["download_url"],
            preview_url=r["preview_url"],
            description=r["description"],
            os_target=r["os_target"],
            version=r["version"],
            author=r["author"],
            license=r["license"],
            rating=r["rating"],
            added_at=r["added_at"],
            source_status=r["source_status"],
        )

    # ── источники ───────────────────────────────────────────────────────────
    def set_source_status(self, name: str, available: bool, latency_ms: int, note: str) -> None:
        """Запомнить результат availability-проверки (вкладка серым при unavailable)."""
        import time

        with self._conn:
            self._conn.execute(
                """INSERT INTO sources (name, available, latency_ms, checked_at, note)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT (name) DO UPDATE SET
                     available = excluded.available,
                     latency_ms = excluded.latency_ms,
                     checked_at = excluded.checked_at,
                     note = excluded.note""",
                (name, int(available), latency_ms, time.time(), note),
            )

    def source_statuses(self) -> dict[str, dict[str, object]]:
        """Текущие статусы источников."""
        cur = self._conn.execute("SELECT * FROM sources")
        return {row["name"]: dict(row) for row in cur.fetchall()}
