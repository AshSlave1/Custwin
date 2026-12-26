"""Журнал изменений: append-only JSONL в %LOCALAPPDATA%\\CustMgr\\journal.jsonl.

Каждая запись применения/отката несёт snapshot_id — это позволяет откатить
любое изменение одним кликом даже после перезапуска приложения.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from core import config

JOURNAL_PATH: Path = config.BASE_DIR / "journal.jsonl"


@dataclass
class JournalEntry:
    """Одна запись журнала."""

    ts: float
    action: str  # "apply" | "rollback" | "snapshot" | "download" | "error"
    category: str  # cursors/sounds/wallpaper/...
    title: str
    snapshot_id: str
    status: str  # "ok" | "failed" | "rolled_back"
    details: str = ""

    def to_json(self) -> str:
        """Сериализация в одну строку."""
        return json.dumps(self.__dict__, ensure_ascii=False)


def write(entry: JournalEntry) -> None:
    """Дописать запись (файл создаётся при необходимости)."""
    config.ensure_dirs()
    with JOURNAL_PATH.open("a", encoding="utf-8") as f:
        f.write(entry.to_json() + "\n")


def read_last(limit: int = 200) -> list[JournalEntry]:
    """Последние записи (новые в конце)."""
    if not JOURNAL_PATH.exists():
        return []
    lines = JOURNAL_PATH.read_text(encoding="utf-8").splitlines()[-limit:]
    out: list[JournalEntry] = []
    for line in lines:
        try:
            out.append(JournalEntry(**json.loads(line)))
        except (json.JSONDecodeError, TypeError):
            continue  # битая строка не роняет чтение журнала
    return out


def record_apply(category: str, title: str, snapshot_id: str, ok: bool, details: str = "") -> None:
    """Шаблонная запись применения."""
    write(
        JournalEntry(
            ts=time.time(),
            action="apply",
            category=category,
            title=title,
            snapshot_id=snapshot_id,
            status="ok" if ok else "failed",
            details=details,
        )
    )


def record_rollback(category: str, title: str, snapshot_id: str, ok: bool, details: str = "") -> None:
    """Шаблонная запись отката."""
    write(
        JournalEntry(
            ts=time.time(),
            action="rollback",
            category=category,
            title=title,
            snapshot_id=snapshot_id,
            status="ok" if ok else "failed",
            details=details,
        )
    )
