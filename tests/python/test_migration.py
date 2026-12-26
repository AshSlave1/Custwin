"""Миграция данных из %LOCALAPPDATA%\\CustMgr в %LOCALAPPDATA%\\Veneer."""
from __future__ import annotations

import json
from pathlib import Path

from core import migration


def _setup(tmp_path: Path) -> tuple[Path, Path]:
    legacy = tmp_path / "Local" / "CustMgr"
    target = tmp_path / "Local" / "Veneer"
    legacy.mkdir(parents=True)
    return legacy, target


def test_missing_legacy_is_noop(tmp_path: Path) -> None:
    target = tmp_path / "Veneer"
    rep = migration.migrate_legacy(tmp_path / "CustMgr", target)
    assert rep.migrated is False
    assert not target.exists()


def test_merges_keeps_newer_and_rewrites_paths(tmp_path: Path) -> None:
    legacy, target = _setup(tmp_path)
    (legacy / "downloads" / "pkg").mkdir(parents=True)
    (legacy / "downloads" / "pkg" / "a.cur").write_bytes(b"old")
    (legacy / "downloads" / "pkg" / "b.cur").write_bytes(b"from-legacy")
    (legacy / "config.json").write_text(json.dumps({"theme_mode": "dark"}), encoding="utf-8")
    snap = legacy / "snapshots" / "s-1"
    snap.mkdir(parents=True)
    cur = str(legacy / "cursors" / "x" / "Arrow.cur")
    (snap / "snapshot.json").write_text(
        json.dumps({"id": "s-1", "entries": [{"kind": "Files", "backups": [
            {"original": cur, "stored_as": "__absent__0", "sha256": ""}]}]}),
        encoding="utf-8",
    )
    jline = json.dumps({"action": "apply", "details": f"файл -> {cur}"}, ensure_ascii=False)
    (legacy / "journal.jsonl").write_text(jline + "\n", encoding="utf-8")

    # В целевой папке уже есть более свежие файлы и свой снапшот.
    (target / "downloads" / "pkg").mkdir(parents=True)
    (target / "downloads" / "pkg" / "a.cur").write_bytes(b"new")
    (target / "snapshots" / "s-2").mkdir(parents=True)
    (target / "snapshots" / "s-2" / "snapshot.json").write_text('{"id": "s-2"}', encoding="utf-8")

    rep = migration.migrate_legacy(legacy, target)

    assert rep.migrated is True
    assert rep.skipped == 1  # a.cur не перезаписан
    assert (target / "downloads" / "pkg" / "a.cur").read_bytes() == b"new"
    assert (target / "downloads" / "pkg" / "b.cur").read_bytes() == b"from-legacy"
    assert json.loads((target / "config.json").read_text(encoding="utf-8"))["theme_mode"] == "dark"
    assert (target / "snapshots" / "s-2" / "snapshot.json").exists()

    # Пути в перенесённых snapshot.json и журнале указывают на Veneer.
    snap_text = (target / "snapshots" / "s-1" / "snapshot.json").read_text(encoding="utf-8")
    assert "CustMgr" not in snap_text
    assert str(target / "cursors" / "x" / "Arrow.cur").replace("\\", "\\\\") in snap_text
    j_text = (target / "journal.jsonl").read_text(encoding="utf-8")
    assert "CustMgr" not in j_text
    assert str(target / "cursors").replace("\\", "\\\\") in j_text
    assert rep.rewritten == 2

    # Старая папка осталась только из-за пропущенного файла.
    assert (legacy / "downloads" / "pkg" / "a.cur").exists()
    assert not (legacy / "config.json").exists()


def test_empty_legacy_removed_and_marker_blocks_rerun(tmp_path: Path) -> None:
    legacy, target = _setup(tmp_path)
    (legacy / "catalog.sqlite3").write_bytes(b"db")
    (legacy / "cursors" / "Scheme").mkdir(parents=True)  # пустой каталог тоже переносится
    rep = migration.migrate_legacy(legacy, target)
    assert rep.moved_files == 1
    assert (target / "catalog.sqlite3").read_bytes() == b"db"
    assert (target / "cursors" / "Scheme").is_dir()
    assert not legacy.exists()
    assert (target / migration.MARKER_NAME).exists()

    # Повторный запуск — ничего не трогает, даже если CustMgr появился снова.
    legacy.mkdir()
    (legacy / "fresh.txt").write_text("x", encoding="utf-8")
    rep2 = migration.migrate_legacy(legacy, target)
    assert rep2.migrated is False
    assert not (target / "fresh.txt").exists()


def test_old_log_is_renamed(tmp_path: Path) -> None:
    legacy, target = _setup(tmp_path)
    (legacy / "logs").mkdir()
    (legacy / "logs" / "custmgr.log").write_text("log", encoding="utf-8")
    migration.migrate_legacy(legacy, target)
    assert (target / "logs" / "veneer.log").read_text(encoding="utf-8") == "log"
