"""Регрессии второго QA-прохода: краши при выходе с живыми потоками,
висячие ссылки на удалённый QThread, тексты снятия/отката, UA и миграция БД.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import QApplication

from assets import strings
from core.config import Config


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


class _SlowWorker(QObject):
    done = Signal()

    def run(self) -> None:
        import time

        time.sleep(0.3)
        self.done.emit()


def test_wait_all_stops_and_drains_guarded_thread(qapp: QApplication) -> None:
    from ui.threads import TaskGuard, live_threads, wait_all

    thread = QThread()
    worker = _SlowWorker()
    TaskGuard(thread, worker)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.done.connect(thread.quit)
    thread.start()
    assert thread.isRunning()
    assert wait_all(5000) is True
    assert not thread.isRunning()
    assert live_threads() == []


def test_is_running_and_wait_thread_ignore_deleted_thread(qapp: QApplication) -> None:
    from ui.threads import is_running, wait_thread

    thread = QThread()
    thread.start()
    thread.quit()
    thread.wait(3000)
    thread.deleteLater()
    qapp.processEvents()
    assert is_running(thread) is False
    wait_thread(thread)  # не должно бросать RuntimeError
    assert is_running(None) is False


def _fake_window() -> Any:
    from ui import main_window as mod

    window = mod.MainWindow.__new__(mod.MainWindow)
    window._cfg = Config()
    window._removing_card = None
    window._rollback_title = ""
    window._refresh_grid_states = lambda: None
    window._refresh_statusbar = lambda: None
    status = type(
        "Status",
        (),
        {"showMessage": lambda self, message, timeout=0: setattr(self, "last", (message, timeout))},
    )()
    window.statusBar = lambda: status
    window._status = status
    return window


def test_remove_done_uses_rollback_templates_without_card(qapp: QApplication) -> None:
    window = _fake_window()
    window._rollback_title = "Тема"
    window._on_remove_done({"restored": 1, "failures": []})
    assert window._status.last[0] == strings.ROLLBACK_LAST_DONE.format(title="Тема")
    window._rollback_title = "Тема"
    window._on_remove_done({"restored": 0, "failures": ["boom"]})
    assert window._status.last[0].startswith(strings.ROLLBACK_LAST_FAILED.format(message="").rstrip())


def test_remove_done_with_card_uses_card_templates(qapp: QApplication) -> None:
    window = _fake_window()
    calls: list[bool] = []
    card = type(
        "Card",
        (),
        {
            "item": type("Item", (), {"title": "Курсоры"})(),
            "set_removing": lambda self, value: calls.append(value),
        },
    )()
    window._removing_card = card
    window._on_remove_done({"restored": 1, "failures": []})
    assert window._status.last[0] == strings.CARD_REMOVED.format(title="Курсоры")
    assert calls == [False]

    window._removing_card = card
    window._on_remove_done({"restored": 0, "failures": ["boom"]})
    assert window._status.last[0].startswith(strings.CARD_REMOVE_FAILED.format(message="").rstrip())


def test_remove_error_uses_rollback_template_without_card(qapp: QApplication) -> None:
    window = _fake_window()
    window._removing_card = None
    window._on_remove_error("denied")
    assert window._status.last[0] == strings.ROLLBACK_LAST_FAILED.format(message="denied")

    card = type(
        "Card",
        (),
        {"item": type("Item", (), {"title": "Курсоры"})(), "set_removing": lambda self, value: None},
    )()
    window._removing_card = card
    window._on_remove_error("denied")
    assert window._status.last[0] == strings.CARD_REMOVE_FAILED.format(message="denied")


def test_user_agent_matches_app_version() -> None:
    from availability import checker
    from core import updater
    from crawler import deviantart, forums, github, telegram, wincustomize

    assert strings.USER_AGENT == f"Veneer/{strings.APP_VERSION}"
    crawler = github.GitHubCrawler.__new__(github.GitHubCrawler)
    crawler._token = ""
    assert strings.USER_AGENT in crawler._html_headers()["User-Agent"]
    assert strings.USER_AGENT in crawler._headers()["User-Agent"]
    assert strings.USER_AGENT in updater._headers("")["User-Agent"]
    assert strings.USER_AGENT in forums._USER_AGENT["User-Agent"]
    for mod in (checker, deviantart, telegram, wincustomize, github):
        src = Path(mod.__file__).read_text(encoding="utf-8")
        assert "Veneer/0.1" not in src
        assert "Mozilla/5.0 Veneer\"" not in src


def test_legacy_db_gets_all_missing_columns(tmp_path: Path) -> None:
    from catalog.db import CatalogDb

    path = tmp_path / "ancient.sqlite3"
    conn = sqlite3.connect(str(path))
    conn.execute(
        "CREATE TABLE items (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, "
        "category TEXT NOT NULL, source_url TEXT NOT NULL)"
    )
    conn.execute("INSERT INTO items (title, category, source_url) VALUES ('A', 'themes', 'https://x/1')")
    conn.commit()
    conn.close()

    db = CatalogDb(path)
    cols = {row["name"] for row in db._conn.execute("PRAGMA table_info(items)")}
    assert {"description", "source", "download_url", "preview_url", "os_target",
            "version", "author", "license", "rating", "added_at", "source_status"} <= cols
    row = db.query()[0]
    assert row.title == "A" and row.description == "" and row.os_target == "unknown"
    assert row.source_status == "ok"
    db.close()


def test_open_folder_failure_is_reported(monkeypatch: pytest.MonkeyPatch, qapp: QApplication) -> None:
    from ui import snapshots_tab as mod

    tab = mod.SnapshotsTab.__new__(mod.SnapshotsTab)
    status = __import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel()
    tab._status = status

    class _BrokenPath:
        def mkdir(self, *args: Any, **kwargs: Any) -> None:
            raise OSError("нет доступа")

    monkeypatch.setattr(mod, "SNAPSHOTS_DIR", _BrokenPath())
    tab._open_folder()
    assert "нет доступа" in status.text()
