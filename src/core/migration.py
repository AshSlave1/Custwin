"""Одноразовый перенос данных из %LOCALAPPDATA%\\CustMgr (старое имя) в %LOCALAPPDATA%\\Veneer.

Миграция идемпотентна: после успешного прогона в целевой папке ставится маркер
`.migrated-from-custmgr`, повторные запуски ничего не делают. Файлы переносятся
с сохранением структуры; совпадающие имена не перезаписываются (целевые
считаются более свежими). В перенесённых `snapshot.json` и журнале абсолютные
пути `...\\Local\\CustMgr\\...` переписываются на `...\\Local\\Veneer\\...`,
иначе откат старых снапшотов указывал бы в никуда.
"""
from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from core import config

LEGACY_APP_NAME = "CustMgr"
MARKER_NAME = ".migrated-from-custmgr"
#: Старые имена файлов, которые при переносе получают новое имя.
_RENAMES: dict[str, str] = {"logs/custmgr.log": "logs/veneer.log"}
#: Файлы, в тексте которых встречаются абсолютные пути рабочей папки.
_REWRITE_NAMES: frozenset[str] = frozenset({"snapshot.json", "journal.jsonl", "journal.jsonl.bak"})

_log = logging.getLogger(__name__)


@dataclass
class MigrationReport:
    """Итог миграции (для лога/тестов)."""

    legacy_dir: Path
    target_dir: Path
    migrated: bool = False
    moved_files: int = 0
    skipped: int = 0
    rewritten: int = 0
    errors: list[str] = field(default_factory=list)


def _rewrite_paths(text: str, legacy_dir: Path, target_dir: Path) -> str:
    """Заменить абсолютные пути старой папки на новую (в сыром и JSON-экранированном виде)."""
    raw_old, raw_new = str(legacy_dir), str(target_dir)
    esc_old = raw_old.replace("\\", "\\\\")
    esc_new = raw_new.replace("\\", "\\\\")
    # Сначала экранированный вариант: он длиннее и не совпадает с сырым.
    text = text.replace(esc_old, esc_new)
    return text.replace(raw_old, raw_new)


def _rewrite_file(path: Path, legacy_dir: Path, target_dir: Path) -> bool:
    """Переписать пути в текстовом файле; True, если файл изменился."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    new = _rewrite_paths(text, legacy_dir, target_dir)
    if new == text:
        return False
    try:
        path.write_text(new, encoding="utf-8")
    except OSError as e:
        _log.warning("не удалось переписать пути в %s: %s", path, e)
        return False
    return True


def migrate_legacy(
    legacy_dir: Path | None = None, target_dir: Path | None = None
) -> MigrationReport:
    """Перенести данные из старой папки CustMgr; безопасно вызывать при каждом старте."""
    legacy = legacy_dir or (Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / LEGACY_APP_NAME)
    target = target_dir or config.BASE_DIR
    report = MigrationReport(legacy_dir=legacy, target_dir=target)

    if not legacy.is_dir():
        return report
    if (target / MARKER_NAME).exists():
        return report

    report.migrated = True
    target.mkdir(parents=True, exist_ok=True)

    for dirpath, _dirnames, _filenames in os.walk(legacy):
        (target / Path(dirpath).relative_to(legacy)).mkdir(parents=True, exist_ok=True)
    for dirpath, _dirnames, filenames in os.walk(legacy):
        for name in filenames:
            src = Path(dirpath) / name
            rel = src.relative_to(legacy).as_posix()
            rel_new = _RENAMES.get(rel.lower(), rel)
            dst = target / rel_new
            if dst.exists():
                report.skipped += 1
                continue
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
            except OSError as e:
                report.errors.append(f"{rel}: {e}")
                continue
            report.moved_files += 1

    # Переписываем пути только в перенесённых (и только что появившихся) файлах.
    for dirpath, _dirnames, filenames in os.walk(target):
        for name in filenames:
            if name in _REWRITE_NAMES:
                if _rewrite_file(Path(dirpath) / name, legacy, target):
                    report.rewritten += 1

    # Убираем опустевшие каталоги старой папки (снизу вверх).
    for dirpath, _dirnames, _filenames in os.walk(legacy, topdown=False):
        try:
            Path(dirpath).rmdir()
        except OSError:
            pass  # не пусто — оставляем как есть

    if not report.errors:
        try:
            (target / MARKER_NAME).write_text("migrated from CustMgr\n", encoding="utf-8")
        except OSError as e:
            report.errors.append(f"маркер: {e}")
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    rep = migrate_legacy()
    print(
        f"migrated={rep.migrated} moved={rep.moved_files} skipped={rep.skipped} "
        f"rewritten={rep.rewritten} errors={len(rep.errors)}"
    )
    for err in rep.errors:
        print("  error:", err)
