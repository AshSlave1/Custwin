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


def _rich_item(
    title: str,
    url: str,
    *,
    category: str = "themes",
    rating: float = 1.0,
    source: str = "github",
    os_target: str = "unknown",
    download: str = "",
    added_at: float = 100.0,
) -> CatalogItem:
    return CatalogItem(
        title=title,
        category=category,
        source_url=url,
        source=source,
        rating=rating,
        os_target=os_target,
        download_url=download,
        added_at=added_at,
    )


def _titles(items: list[CatalogItem]) -> list[str]:
    return [i.title for i in items]


def test_sort_modes(tmp_path: Path) -> None:
    db = CatalogDb(tmp_path / "c.sqlite3")
    db.upsert_items([
        _rich_item("Beta", "https://x/1", rating=2.0, source="vk", added_at=3.0),
        _rich_item("alpha", "https://x/2", rating=5.0, source="github", added_at=1.0),
        _rich_item("Gamma", "https://x/3", rating=1.0, source="7themes", added_at=2.0),
    ])
    assert _titles(db.query(sort="rating")) == ["alpha", "Beta", "Gamma"]
    assert _titles(db.query(sort="name")) == ["alpha", "Beta", "Gamma"]
    assert _titles(db.query(sort="added")) == ["Beta", "Gamma", "alpha"]
    assert _titles(db.query(sort="source")) == ["Gamma", "alpha", "Beta"]
    # Неизвестный ключ честно падает на рейтинг, а не сыпется исключением.
    assert _titles(db.query(sort="bogus")) == ["alpha", "Beta", "Gamma"]
    db.close()


def test_applicable_sort_and_link_filter(tmp_path: Path) -> None:
    db = CatalogDb(tmp_path / "c.sqlite3")
    db.upsert_items([
        _rich_item("NoPackage", "https://x/1", rating=5.0),
        _rich_item("HasPackage", "https://x/2", rating=1.0, download="https://x/p.zip"),
    ])
    assert _titles(db.query(sort="applicable")) == ["HasPackage", "NoPackage"]
    assert _titles(db.query(link_filter="with")) == ["HasPackage"]
    assert _titles(db.query(link_filter="without")) == ["NoPackage"]
    # Без фильтра — дефолтная сортировка по рейтингу (у NoPackage он выше).
    assert _titles(db.query(link_filter="any")) == ["NoPackage", "HasPackage"]
    db.close()


def test_os_filter(tmp_path: Path) -> None:
    db = CatalogDb(tmp_path / "c.sqlite3")
    db.upsert_items([
        _rich_item("Win10Only", "https://x/1", os_target="win10"),
        _rich_item("Win11Only", "https://x/2", os_target="24H2"),
        _rich_item("Both", "https://x/3", os_target="22H2"),
        _rich_item("Unknown", "https://x/4", os_target="unknown"),
    ])
    assert set(_titles(db.query(os_filter="win10"))) == {"Win10Only", "Both"}
    assert set(_titles(db.query(os_filter="win11"))) == {"Win11Only", "Both"}
    assert len(db.query(os_filter="any")) == 4
    db.close()


def test_compat_sort_prefers_matching_family_then_unknown_last(tmp_path: Path) -> None:
    db = CatalogDb(tmp_path / "c.sqlite3")
    db.upsert_items([
        _rich_item("Win11Only", "https://x/1", os_target="win11", rating=5.0),
        _rich_item("Win10Only", "https://x/2", os_target="win10", rating=1.0),
        _rich_item("Unknown", "https://x/3", os_target="unknown", rating=9.0),
    ])
    assert _titles(db.query(sort="compat", os_family="win10")) == [
        "Win10Only", "Win11Only", "Unknown",
    ]
    assert _titles(db.query(sort="compat", os_family="win11")) == [
        "Win11Only", "Win10Only", "Unknown",
    ]
    db.close()


def test_installed_filter(tmp_path: Path) -> None:
    db = CatalogDb(tmp_path / "c.sqlite3")
    db.upsert_items([
        _rich_item("A", "https://x/1"),
        _rich_item("B", "https://x/2"),
        _rich_item("C", "https://x/3", category="cursors"),
    ])
    installed = {("themes", "A")}
    assert _titles(db.query(installed_filter="yes", installed=installed)) == ["A"]
    assert set(_titles(db.query(installed_filter="no", installed=installed))) == {"B", "C"}
    assert db.query(installed_filter="yes", installed=set()) == []
    assert len(db.query(installed_filter="no", installed=set())) == 3
    db.close()


def test_source_filter_and_sources_listing(tmp_path: Path) -> None:
    db = CatalogDb(tmp_path / "c.sqlite3")
    db.upsert_items([
        _rich_item("FromGH", "https://x/1", source="github"),
        _rich_item("FromVK", "https://x/2", source="vk"),
        _rich_item("CursorGH", "https://x/3", source="github", category="cursors"),
    ])
    assert db.sources("themes") == ["github", "vk"]
    assert db.sources() == ["github", "vk"]
    assert db.sources("sounds") == []
    assert _titles(db.query(source="vk")) == ["FromVK"]
    db.close()
