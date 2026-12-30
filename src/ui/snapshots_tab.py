"""Вкладка «Снапшоты»: список снапшотов из ядра, восстановление одним кликом
(с подтверждением), открытие папки снапшотов.

Все вызовы ядра выполняются в QThread-воркерах через сигналы — главный поток UI
не блокируется на реестре/файловых операциях.
"""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from assets import strings
from core import journal, kernel
from core.config import SNAPSHOTS_DIR
from core.logger import get
from ui.threads import TaskGuard as _TaskGuard
from ui.threads import is_running, wait_thread

log = get(__name__)


class SnapshotListWorker(QObject):
    """Чтение списка снапшотов в отдельном потоке."""

    done = Signal(list)
    failed = Signal(str)

    def run(self) -> None:
        try:
            self.done.emit(kernel.list_snapshots())
        except Exception as e:
            self.failed.emit(strings.kernel_message(str(e)))


class SnapshotRestoreWorker(QObject):
    """Восстановление снапшота в отдельном потоке."""

    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, snapshot_id: str) -> None:
        super().__init__()
        self._snapshot_id = snapshot_id

    def run(self) -> None:
        try:
            self.done.emit(kernel.restore_snapshot(self._snapshot_id))
        except Exception as e:
            self.failed.emit(strings.kernel_message(str(e)))


class SnapshotsTab(QWidget):
    """Список снапшотов + действия."""

    #: Сигнал после успешного отката из вкладки — главное окно обновляет карточки.
    restored = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._thread: QThread | None = None
        self._worker: Any = None
        self._pending_reload = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        title = QLabel(strings.TAB_NAMES["snapshots"])
        title.setObjectName("tabHeading")
        lay.addWidget(title)

        header = QLabel(strings.SNAPSHOTS_HINT)
        header.setObjectName("sectionHint")
        header.setWordWrap(True)
        lay.addWidget(header)

        self._list = QListWidget()
        self._list.setObjectName("snapshotList")
        self._list.setAlternatingRowColors(False)
        lay.addWidget(self._list, 1)

        row = QHBoxLayout()
        self._restore_btn = QPushButton(strings.SNAPSHOTS_RESTORE)
        self._restore_btn.setObjectName("dangerButton")
        self._restore_btn.clicked.connect(self._restore_selected)
        row.addWidget(self._restore_btn)
        open_btn = QPushButton(strings.SNAPSHOTS_OPEN_FOLDER)
        open_btn.clicked.connect(self._open_folder)
        row.addWidget(open_btn)
        refresh_btn = QPushButton(strings.SNAPSHOTS_REFRESH)
        refresh_btn.clicked.connect(self.reload)
        row.addWidget(refresh_btn)
        row.addStretch(1)
        lay.addLayout(row)

        self._status = QLabel("")
        self._status.setObjectName("statusNote")
        self._status.setWordWrap(True)
        lay.addWidget(self._status)
        self.reload()

    def _run_worker(
        self,
        worker: Any,
        on_done: Callable[[Any], None],
        on_failed: Callable[[str], None],
    ) -> None:
        if is_running(self._thread):
            # Прежний поток ещё в пути — новый запрос отложен до его завершения.
            # (В частности, reload() из _on_restored: сигнал done приходит раньше
            # finished, и поток восстановления формально ещё isRunning.)
            self._pending_reload = True
            return
        self._worker = worker
        thread = QThread()
        self._thread = thread
        _TaskGuard(thread, worker)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.done.connect(on_done)
        worker.failed.connect(on_failed)
        worker.done.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(self._on_worker_finished)
        thread.start()

    def _on_worker_finished(self) -> None:
        self._thread = None
        self._worker = None
        pending = getattr(self, "_pending_reload", False)
        self._pending_reload = False
        if pending:
            self.reload()

    def reload(self) -> None:
        """Перечитать список из ядра (в фоновом потоке)."""
        self._list.clear()
        if not kernel.KERNEL_AVAILABLE:
            self._list.addItem(strings.HEADER_KERNEL_DOWN)
            self._restore_btn.setEnabled(False)
            return
        self._restore_btn.setEnabled(False)
        self._run_worker(SnapshotListWorker(), self._on_loaded, self._on_error)

    def _on_loaded(self, snaps: list[dict[str, Any]]) -> None:
        self._list.clear()
        self._snaps: dict[str, dict[str, Any]] = {}
        if not snaps:
            self._list.addItem(strings.SNAPSHOTS_EMPTY)
            self._restore_btn.setEnabled(False)
            return
        self._restore_btn.setEnabled(True)
        for s in snaps:
            label = strings.SNAPSHOTS_SEPARATOR.join(
                (
                    s["id"],
                    s["description"],
                    s["category"],
                    f"{strings.SNAPSHOTS_ENTRIES}: {s['entries']}",
                )
            )
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, s["id"])
            self._list.addItem(item)
            self._snaps[str(s["id"])] = s

    def _on_error(self, message: str) -> None:
        self._status.setText(f"{strings.SNAPSHOTS_ERROR}: {strings.kernel_message(message)}")
        self._restore_btn.setEnabled(True)

    def _on_restore_error(self, message: str) -> None:
        self._status.setText(
            f"{strings.SNAPSHOTS_RESTORE_FAILED}: {strings.kernel_message(message)}"
        )
        self._restore_btn.setEnabled(True)

    def _restore_selected(self) -> None:
        item = self._list.currentItem()
        if item is None:
            return
        snap_id = item.data(Qt.ItemDataRole.UserRole)
        if not snap_id:
            return  # строка-подсказка («снапшотов нет» / «ядро недоступно»)
        box = QMessageBox(self)
        box.setWindowTitle(strings.SNAPSHOTS_RESTORE)
        box.setText(f"{strings.SNAPSHOTS_CONFIRM}\n\n{snap_id}")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        self._restore_btn.setEnabled(False)
        self._restore_id = snap_id
        self._run_worker(
            SnapshotRestoreWorker(snap_id),
            self._on_restored,
            self._on_restore_error,
        )

    def _on_restored(self, report: dict[str, Any]) -> None:
        fails = report.get("failures", [])
        meta = getattr(self, "_snaps", {}).get(getattr(self, "_restore_id", ""), {})
        # Ручной откат из вкладки — тоже изменение системы: пишем в журнал,
        # иначе карточки продолжали бы показывать «установлено».
        journal.record_rollback(
            str(meta.get("category", "")),
            str(meta.get("description", "")),
            str(getattr(self, "_restore_id", "")),
            ok=not fails,
            details="; ".join(strings.kernel_message(str(f)) for f in fails),
        )
        self.restored.emit()
        self._status.setText(
            f"{strings.SNAPSHOTS_RESTORED}: {report.get('restored', 0)}."
            + (
                f" {strings.SNAPSHOTS_ERRORS}: "
                + "; ".join(strings.kernel_message(str(f)) for f in fails)
                if fails
                else ""
            )
        )
        # reload() при ещё живом потоке восстановления ставится в очередь
        # (_pending_reload) и стартует по thread.finished.
        self.reload()

    def _open_folder(self) -> None:
        # Открытие папки штатным проводником — это НЕ сторонняя утилита кастомизации.
        try:
            SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(str(SNAPSHOTS_DIR))  # noqa: S606 — штатный проводник
            else:
                subprocess.Popen(["xdg-open", str(SNAPSHOTS_DIR)])
        except OSError as e:
            log.warning("open folder: %s", e)
            self._status.setText(strings.SNAPSHOTS_OPEN_FOLDER_FAILED.format(message=e))

    def stop_threads(self, timeout_ms: int = 3000) -> None:
        """Дождаться фонового потока перед закрытием окна."""
        wait_thread(self._thread, timeout_ms)
