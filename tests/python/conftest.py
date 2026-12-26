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
    """Тесты не должны писать в боевой %LOCALAPPDATA%\\CustMgr\\journal.jsonl:
    иначе в статус-баре приложения всплывают записи «Test / snap-1»."""
    from core import journal

    monkeypatch.setattr(journal, "JOURNAL_PATH", tmp_path / "journal.jsonl")
