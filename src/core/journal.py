"""Журнал изменений: append-only JSONL в %LOCALAPPDATA%\\Veneer\\journal.jsonl.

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


def read_all() -> list[JournalEntry]:
    """Все записи журнала в хронологическом порядке (новые в конце)."""
    if not JOURNAL_PATH.exists():
        return []
    try:
        lines = JOURNAL_PATH.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return []  # журнал нечитаем/не UTF-8 — не роняем карточки и откат
    out: list[JournalEntry] = []
    for line in lines:
        try:
            out.append(JournalEntry(**json.loads(line)))
        except (json.JSONDecodeError, TypeError):
            continue  # битая строка не роняет чтение журнала
    return out


def read_last(limit: int = 200) -> list[JournalEntry]:
    """Последние записи (новые в конце)."""
    return read_all()[-limit:]


def installed_state() -> dict[str, JournalEntry]:
    """Что установлено в системе сейчас, по категориям (верхушка стека).

    Журнал append-only, поэтому состояние восстанавливается проходом по нему:
    успешное применение кладёт запись в стек категории, успешный откат по её
    snapshot_id снимает запись со стека. Верхушка — текущая установка; откат
    последней возвращает предыдущую, как оно и происходит в системе.
    """
    stacks: dict[str, list[JournalEntry]] = {}
    for entry in read_all():
        if entry.status != "ok":
            continue
        stack = stacks.setdefault(entry.category, [])
        if entry.action == "apply":
            stack.append(entry)
        elif entry.action == "rollback":
            stack[:] = [e for e in stack if e.snapshot_id != entry.snapshot_id]
    return {cat: stack[-1] for cat, stack in stacks.items() if stack}


def current_install(category: str) -> JournalEntry | None:
    """Текущая установка категории (None — ничего не стоит)."""
    return installed_state().get(category)


def last_apply() -> JournalEntry | None:
    """Последняя успешная установка, которая ещё не откачена.

    Нужна кнопке «Откатить последнее» в шапке: идём по журналу с конца и
    пропускаем снапшоты, по которым уже был успешный откат.
    """
    entries = read_all()
    rolled_back = {
        e.snapshot_id
        for e in entries
        if e.action == "rollback" and e.status == "ok" and e.snapshot_id
    }
    for e in reversed(entries):
        if e.action != "apply" or e.status != "ok" or not e.snapshot_id:
            continue
        if e.snapshot_id in rolled_back:
            continue
        return e
    return None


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
