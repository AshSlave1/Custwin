"""pytest-конфигурация: добавляем src/ в sys.path, чтобы импорты `core.*`,
`catalog.*` и т.д. работали так же, как при запуске приложения.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(autouse=True)
def _isolate_journal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Тесты не должны писать в боевой %LOCALAPPDATA%\\Veneer\\journal.jsonl:
    иначе в статус-баре приложения всплывают записи «Test / snap-1»."""
    from core import journal

    monkeypatch.setattr(journal, "JOURNAL_PATH", tmp_path / "journal.jsonl")

    import presets

    monkeypatch.setattr(presets, "PRESETS_PATH", tmp_path / "presets.json")

    from crawler import page_cache

    monkeypatch.setattr(page_cache, "cache_path", lambda: tmp_path / "page_cache.json")


@pytest.fixture(autouse=True)
def _drain_ui_threads() -> object:
    """Дождаться фоновых QThread после теста.

    В приложении это делает `wait_all` перед выходом; без этого Qt разрушает
    ещё работающий поток при уничтожении процесса.
    """
    yield
    try:
        from ui.threads import wait_all
    except Exception:
        return
    wait_all(5000)
