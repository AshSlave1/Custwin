"""SQLite-каталог: upsert/дедупликация/поиск/статусы источников."""
from __future__ import annotations

from pathlib import Path

from catalog.db import CatalogDb
from catalog.models import CatalogItem


def _item(title: str, url: str, category: str = "themes", rating: float = 1.0) -> CatalogItem:
    return CatalogItem(title=title, category=category, source_url=url, source="github", rating=rating)


def test_upsert_dedupes_by_source_url(tmp_path: Path) -> None:
    db = CatalogDb(tmp_path / "c.sqlite3")
    db.upsert_items([_item("A", "https://x/1")])
    db.upsert_items([_item("A v2", "https://x/1")])  # тот же URL — обновление, не дубль
    rows = db.query("themes")
    assert len(rows) == 1
    assert rows[0].title == "A v2"
    db.close()


def test_search_and_filter(tmp_path: Path) -> None:
    db = CatalogDb(tmp_path / "c.sqlite3")
    db.upsert_items([
        _item("Fluent Dark", "https://x/1", "themes", 3.0),
        _item("Mojave Cursors", "https://x/2", "cursors", 1.0),
        _item("Fluent Light", "https://x/3", "themes", 5.0),
    ])
    assert len(db.query("themes")) == 2
    assert len(db.query("cursors")) == 1
    found = db.query("themes", search="dark")
    assert len(found) == 1 and found[0].title == "Fluent Dark"
    top = db.query("themes")[0]
    assert top.title == "Fluent Light"  # сортировка по рейтингу
    stats = db.stats()
    assert stats == {"themes": 2, "cursors": 1}
    db.close()


def test_description_roundtrip(tmp_path: Path) -> None:
    db = CatalogDb(tmp_path / "c.sqlite3")
    item = _item("Fluent Dark", "https://x/1")
    item.description = "Тёмная тема для 22H2"
    db.upsert_items([item])
    assert db.query("themes")[0].description == "Тёмная тема для 22H2"
    db.close()


def test_legacy_readme_link_is_cleared_on_open(tmp_path: Path) -> None:
    db = CatalogDb(tmp_path / "c.sqlite3")
    legacy = _item("Old", "https://github.com/owner/repo")
    legacy.download_url = "https://raw.githubusercontent.com/owner/repo/main/README.md"
    good = _item("Good", "https://github.com/owner/good")
    good.download_url = "https://github.com/owner/good/releases/download/v1/Good.zip"
    db.upsert_items([legacy, good])
    db.close()

    db = CatalogDb(tmp_path / "c.sqlite3")  # повторное открытие = миграция
    by_title = {i.title: i.download_url for i in db.query()}
    assert by_title == {
        "Old": "",
        "Good": "https://github.com/owner/good/releases/download/v1/Good.zip",
    }
    db.close()


def test_legacy_db_migrates_description(tmp_path: Path) -> None:
    import sqlite3

    path = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(str(path))
    conn.execute(
        "CREATE TABLE items (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, "
        "category TEXT NOT NULL, source TEXT NOT NULL DEFAULT '', source_url TEXT NOT NULL, "
        "download_url TEXT NOT NULL DEFAULT '', preview_url TEXT NOT NULL DEFAULT '', "
        "os_target TEXT NOT NULL DEFAULT 'unknown', version TEXT NOT NULL DEFAULT '', "
        "author TEXT NOT NULL DEFAULT '', license TEXT NOT NULL DEFAULT '', "
        "rating REAL NOT NULL DEFAULT 0, added_at REAL NOT NULL, "
        "source_status TEXT NOT NULL DEFAULT 'ok', UNIQUE (source_url))"
    )
    conn.commit()
    conn.close()

    db = CatalogDb(path)
    db.upsert_items([_item("Legacy", "https://x/legacy")])
    assert db.query("themes")[0].description == ""
    db.close()


def test_source_status_roundtrip(tmp_path: Path) -> None:
    db = CatalogDb(tmp_path / "c.sqlite3")
    db.set_source_status("deviantart", False, -1, "не ответил за 5 с")
    st = db.source_statuses()["deviantart"]
    assert st["available"] == 0
    assert "5" in str(st["note"])
    db.close()
