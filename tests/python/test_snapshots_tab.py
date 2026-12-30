from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import Qt, QThread
from PySide6.QtWidgets import QApplication

from assets import strings


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_snapshot_workers_emit_results_and_localised_errors(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication) -> None:
    from ui import snapshots_tab as mod

    got: list[Any] = []
    monkeypatch.setattr(mod.kernel, "list_snapshots", lambda: [{"id": "s-1"}])
    worker = mod.SnapshotListWorker()
    worker.done.connect(got.append)
    worker.run()
    assert got == [[{"id": "s-1"}]]

    errors: list[str] = []
    monkeypatch.setattr(
        mod.kernel,
        "list_snapshots",
        lambda: (_ for _ in ()).throw(RuntimeError("unknown failure")),
    )
    worker = mod.SnapshotListWorker()
    worker.failed.connect(errors.append)
    worker.run()
    assert errors == ["unknown failure"]

    restored: list[Any] = []
    monkeypatch.setattr(mod.kernel, "restore_snapshot", lambda sid: {"id": sid, "restored": 2})
    worker = mod.SnapshotRestoreWorker("s-2")
    worker.done.connect(restored.append)
    worker.run()
    assert restored == [{"id": "s-2", "restored": 2}]


def test_snapshot_tab_loads_empty_and_rows(qapp: QApplication) -> None:
    from ui import snapshots_tab as mod

    tab = mod.SnapshotsTab.__new__(mod.SnapshotsTab)
    tab._list = __import__("PySide6.QtWidgets", fromlist=["QListWidget"]).QListWidget()
    tab._restore_btn = __import__("PySide6.QtWidgets", fromlist=["QPushButton"]).QPushButton()
    tab._on_loaded([])
    assert tab._list.count() == 1
    assert tab._list.item(0).text() == strings.SNAPSHOTS_EMPTY
    assert not tab._restore_btn.isEnabled()

    tab._on_loaded([{"id": "s-1", "description": "Тема", "category": "themes", "entries": 3}])
    assert tab._list.count() == 1
    assert tab._list.item(0).data(Qt.ItemDataRole.UserRole) == "s-1"
    assert tab._restore_btn.isEnabled()


def test_snapshot_tab_restore_records_journal_and_emits(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication) -> None:
    from ui import snapshots_tab as mod

    tab = mod.SnapshotsTab.__new__(mod.SnapshotsTab)
    tab._snaps = {"s-1": {"category": "themes", "description": "Тема"}}
    tab._restore_id = "s-1"
    tab._status = __import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel()
    tab._restore_btn = __import__("PySide6.QtWidgets", fromlist=["QPushButton"]).QPushButton()
    tab.reload = lambda: None
    emitted: list[bool] = []
    tab.restored = type("Signal", (), {"emit": lambda self: emitted.append(True)})()
    records: list[tuple[Any, ...]] = []
    monkeypatch.setattr(
        mod.journal,
        "record_rollback",
        lambda *args, **kwargs: records.append((*args, kwargs)),
    )
    tab._on_restored({"restored": 2, "failures": ["unknown failure"]})
    assert records[0][0:3] == ("themes", "Тема", "s-1")
    assert records[0][3]["ok"] is False
    assert records[0][3]["details"] == "unknown failure"
    assert emitted == [True]
    assert strings.SNAPSHOTS_RESTORED in tab._status.text()
    assert strings.SNAPSHOTS_ERRORS in tab._status.text()


def test_snapshot_reload_handles_kernel_down(monkeypatch: pytest.MonkeyPatch, qapp: QApplication) -> None:
    from ui import snapshots_tab as mod

    tab = mod.SnapshotsTab.__new__(mod.SnapshotsTab)
    tab._list = __import__("PySide6.QtWidgets", fromlist=["QListWidget"]).QListWidget()
    tab._restore_btn = __import__("PySide6.QtWidgets", fromlist=["QPushButton"]).QPushButton()
    monkeypatch.setattr(mod.kernel, "KERNEL_AVAILABLE", False)
    tab.reload()
    assert tab._list.item(0).text() == strings.HEADER_KERNEL_DOWN
    assert not tab._restore_btn.isEnabled()


def test_run_worker_queues_reload_while_thread_is_running(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication) -> None:
    from ui import snapshots_tab as mod

    tab = mod.SnapshotsTab()
    running = QThread()
    running.start()
    tab._thread = running
    tab._pending_reload = False
    tab._run_worker(object(), lambda _: None, lambda _: None)
    assert tab._pending_reload is True
    running.quit()
    running.wait()
    tab._thread = None
    tab.deleteLater()
