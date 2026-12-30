"""Журнал установок: состояние «что стоит сейчас» по категориям.

Журнал append-only; `installed_state()`/`current_install()` восстанавливают
текущую установку проходом по записям: apply кладёт в стек, rollback по тому
же snapshot_id снимает, верхушка стека — то, что стоит в системе.
"""
from __future__ import annotations

from core import journal


def test_empty_journal_has_no_installs() -> None:
    assert journal.installed_state() == {}
    assert journal.current_install("cursors") is None


def test_failed_apply_is_ignored() -> None:
    journal.record_apply("cursors", "Broken", "s-0", ok=False)
    assert journal.installed_state() == {}


def test_apply_makes_install_current() -> None:
    journal.record_apply("cursors", "BlueArchive", "s-1", ok=True)
    state = journal.current_install("cursors")
    assert state is not None
    assert state.title == "BlueArchive"
    assert state.snapshot_id == "s-1"


def test_rollback_removes_only_matching_snapshot() -> None:
    journal.record_apply("cursors", "A", "s-1", ok=True)
    journal.record_apply("sounds", "B", "s-2", ok=True)
    journal.record_rollback("cursors", "A", "s-1", ok=True)
    assert journal.current_install("cursors") is None
    assert journal.current_install("sounds") is not None


def test_rollback_of_previous_install_restores_older_one() -> None:
    """Стек: повторная установка поверх, снятие верхней возвращает прежнюю."""
    journal.record_apply("cursors", "Old", "s-1", ok=True)
    journal.record_apply("cursors", "New", "s-2", ok=True)
    assert journal.current_install("cursors").title == "New"  # type: ignore[union-attr]
    journal.record_rollback("cursors", "New", "s-2", ok=True)
    assert journal.current_install("cursors").title == "Old"  # type: ignore[union-attr]


def test_failed_rollback_keeps_install() -> None:
    journal.record_apply("cursors", "A", "s-1", ok=True)
    journal.record_rollback("cursors", "A", "s-1", ok=False)
    assert journal.current_install("cursors") is not None


def test_categories_are_independent() -> None:
    journal.record_apply("cursors", "C", "s-1", ok=True)
    journal.record_apply("wallpaper", "W", "s-2", ok=True)
    state = journal.installed_state()
    assert set(state) == {"cursors", "wallpaper"}
    assert state["cursors"].title == "C"
    assert state["wallpaper"].title == "W"


def test_broken_line_does_not_break_state(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "journal.jsonl"
    monkeypatch.setattr(journal, "JOURNAL_PATH", path)
    journal.record_apply("cursors", "A", "s-1", ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write("{битая строка\n")
    assert journal.current_install("cursors") is not None


def test_read_last_returns_tail_in_order() -> None:
    journal.record_apply("cursors", "A", "s-1", ok=True)
    journal.record_apply("cursors", "B", "s-2", ok=True)
    tail = journal.read_last(1)
    assert len(tail) == 1
    assert tail[0].title == "B"


def test_last_apply_skips_failed_and_rolled_back() -> None:
    assert journal.last_apply() is None
    journal.record_apply("cursors", "A", "s-1", ok=True)
    journal.record_apply("cursors", "Broken", "s-2", ok=False)
    last = journal.last_apply()
    assert last is not None and last.title == "A"
    journal.record_rollback("cursors", "A", "s-1", ok=True)
    assert journal.last_apply() is None
    journal.record_apply("wallpaper", "W", "s-3", ok=True)
    last = journal.last_apply()
    assert last is not None and last.title == "W"


def test_last_apply_ignores_failed_rollback() -> None:
    journal.record_apply("cursors", "A", "s-1", ok=True)
    journal.record_rollback("cursors", "A", "s-1", ok=False)
    last = journal.last_apply()
    assert last is not None and last.title == "A"
