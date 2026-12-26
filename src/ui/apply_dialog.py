"""Экран применения: пошаговый прогресс с подписью шага, «Отменить» до
критической точки, после успеха — «Успешно» + «Откатить» одним кликом.

Приложение выполняется в QThread (UI дышит); предупреждение совместимости
показывается ДО старта с явным подтверждением.
"""
from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from assets import strings
from catalog.models import CatalogItem
from core import kernel
from core.logger import get
from orchestrator.apply_flow import ApplyFlow, FlowError, FlowResult, rollback
from packages.errors import PackageError
from packages.resolve import ResolvedPackage, resolve_item

log = get(__name__)

def steps() -> list[str]:
    """Подписи шагов на текущем языке (лениво: язык выбирается до окна)."""
    return [
        strings.APPLY_STEP_PREPARE,
        strings.APPLY_STEP_COMPAT,
        strings.APPLY_STEP_APPLY,
        strings.APPLY_STEP_BROADCAST,
    ]


def is_msstyles_item(item: CatalogItem) -> bool:
    """Карточка ведёт прямо на .msstyles (а не на архив .theme)."""
    return bool(item.download_url) and item.download_url.lower().endswith(".msstyles")


class _TaskGuard(QObject):
    """Держит QThread и воркер живыми до `finished`.

    QThread, припаркованный к диалогу, умирает вместе с ним и Qt падает
    («QThread: Destroyed while thread is still running»). Гард живёт в
    модульном реестре, поэтому переживает уничтожение диалога и прибирает
    поток только после реального завершения.
    """

    def __init__(self, thread: QThread, worker: QObject) -> None:
        super().__init__()
        self._thread = thread
        self._worker = worker
        _LIVE_GUARDS.add(self)
        thread.finished.connect(self._cleanup)

    def _cleanup(self) -> None:
        _LIVE_GUARDS.discard(self)
        self._worker.deleteLater()
        self._thread.deleteLater()


#: Реестр живых гардов: без него Python собрал бы гард сразу после создания.
_LIVE_GUARDS: set[_TaskGuard] = set()


class ApplyWorker(QObject):
    """Воркер применения (отдельный поток).

    Стадия 0 — подготовка пакета: скачивание, распаковка, разбор формата.
    Только на ней отмена честная (флаг читает загрузчик). Внутри Rust-вызова
    ядро прервать нельзя — кнопка «Отменить» там уже неактивна.
    """

    progress = Signal(str, int)  # подпись шага, процент
    done = Signal(object)        # FlowResult
    error = Signal(str, bool)    # сообщение, deny?

    def __init__(self, item: CatalogItem, confirm_warn: bool) -> None:
        super().__init__()
        self._item = item
        self._confirm = confirm_warn
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        """Попросить отменить загрузку (сработает на ближайшем чанке)."""
        self._cancel.set()

    def run(self) -> None:
        cancel = self._cancel

        def resolve() -> ResolvedPackage:
            return resolve_item(
                self._item,
                progress=lambda text: self.progress.emit(text, self._prep_percent(text)),
                cancel=cancel,
            )

        flow = ApplyFlow(
            category=self._item.category,
            title=self._item.title,
            os_target=self._item.os_target,
            payload={},
            is_msstyles=is_msstyles_item(self._item),
            resolver=resolve,
        )

        def progress(name: str, i: int, total: int) -> None:
            self.progress.emit(name, int(i / total * 100))

        try:
            result = flow.run(confirm_warn=self._confirm, progress=progress)
            self.done.emit(result)
        except (FlowError, PackageError) as e:
            if cancel.is_set():
                self.error.emit(strings.APPLY_CANCELLED_BY_USER, False)
                return
            deny = getattr(e, "deny", False)
            self.error.emit(str(e), bool(deny))
        except kernel.KernelUnavailable as e:
            self.error.emit(str(e), False)
        except Exception as e:  # неожиданное — лог + честное сообщение
            log.exception("apply worker")
            self.error.emit(f"{strings.APPLY_UNEXPECTED}: {e}", False)

    @staticmethod
    def _prep_percent(text: str) -> int:
        """Текст прогресса загрузки → процент в диапазоне стадии подготовки (0..20)."""
        if text.endswith("%"):
            head = text.rsplit(":", 1)[-1].strip().rstrip("%")
            if head.isdigit():
                return min(20, int(head) * 20 // 100)
        return 5


class RollbackWorker(QObject):
    """Откат по snapshot_id в отдельном потоке (UI не блокируется)."""

    done = Signal(dict)
    error = Signal(str)

    def __init__(self, category: str, title: str, snapshot_id: str) -> None:
        super().__init__()
        self._category = category
        self._title = title
        self._snapshot_id = snapshot_id

    def run(self) -> None:
        try:
            self.done.emit(rollback(None, self._category, self._title, self._snapshot_id))
        except Exception as e:
            self.error.emit(str(e))


class ApplyDialog(QDialog):
    """Модальный экран применения."""

    def __init__(self, item: CatalogItem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._item = item
        self._result: FlowResult | None = None
        self._thread: QThread | None = None
        self._rollback_thread: QThread | None = None
        self._worker: ApplyWorker | None = None
        self._rollback_worker: RollbackWorker | None = None
        self._close_requested = False
        self._closing = False
        self.setWindowTitle(f"{strings.APPLY_TITLE}: {item.title}")
        self.setModal(True)
        self.setMinimumWidth(480)
        self._build()
        self._maybe_confirm_warn()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(12)

        title = QLabel(self._item.title)
        title.setObjectName("dialogTitle")
        lay.addWidget(title)

        self._step_label = QLabel(strings.APPLY_STEP_PREPARE)
        self._step_label.setObjectName("stepLabel")
        lay.addWidget(self._step_label)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setObjectName("applyProgress")
        lay.addWidget(self._bar)

        self._steps_view = QLabel("\n".join(f"• {s}" for s in steps()))
        self._steps_view.setObjectName("stepsList")
        lay.addWidget(self._steps_view)

        self._message = QLabel("")
        self._message.setObjectName("dialogMessage")
        self._message.setWordWrap(True)
        lay.addWidget(self._message)

        row = QHBoxLayout()
        self._cancel_btn = QPushButton(strings.APPLY_CANCEL)
        self._cancel_btn.setToolTip(strings.APPLY_CANCEL_HINT)
        self._cancel_btn.clicked.connect(self._on_cancel)
        row.addWidget(self._cancel_btn)
        row.addStretch(1)
        self._rollback_btn = QPushButton(strings.APPLY_ROLLBACK)
        self._rollback_btn.setObjectName("dangerButton")
        self._rollback_btn.setVisible(False)
        self._rollback_btn.clicked.connect(self._on_rollback)
        row.addWidget(self._rollback_btn)
        self._close_btn = QPushButton(strings.APPLY_CLOSE)
        self._close_btn.clicked.connect(self.accept)
        row.addWidget(self._close_btn)
        lay.addLayout(row)

    def _maybe_confirm_warn(self) -> None:
        """Предупреждение (unknown/старее) — до старта, с явным подтверждением."""
        if not self._item.download_url:
            self._message.setText(strings.APPLY_NO_LINK)
            self._cancel_btn.setEnabled(False)
            self._bar.setValue(100)
            self._step_label.setText(strings.APPLY_FAILED)
            return
        level, message = kernel.check_compatibility(
            self._item.os_target,
            is_msstyles_item(self._item),
        )
        if level == "deny":
            self._message.setText(message)
            self._cancel_btn.setEnabled(False)
            self._bar.setValue(100)
            self._step_label.setText(strings.DENY_TITLE)
            return
        if level == "warn":
            box = QMessageBox(self)
            box.setWindowTitle(strings.APPLY_WARN_CONFIRM)
            box.setText(message)
            box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
            if box.exec() != QMessageBox.StandardButton.Ok:
                self._step_label.setText(strings.APPLY_CANCELLED_BY_USER)
                self._cancel_btn.setEnabled(False)
                return
        if is_msstyles_item(self._item) and not self._ensure_theme_hook():
            return
        self._start_worker(confirm_warn=True)

    def _stop_with(self, title: str, message: str) -> None:
        """Показать сообщение, заглушить диалог (применение не запускается)."""
        self._step_label.setText(title)
        self._message.setText(message)
        self._cancel_btn.setEnabled(False)
        self._bar.setValue(100)

    def _ensure_theme_hook(self) -> bool:
        """Перед применением «голого» .msstyles убедиться, что хук темы загружен.

        Возвращает True, если можно запускать применение. Иначе показывает
        честное объяснение: установка хука (с подтверждением) и перезагрузка.
        """
        try:
            st = kernel.get_theme_hook_status()
        except Exception as e:
            log.exception("theme hook status")
            self._stop_with(strings.APPLY_FAILED, strings.HOOK_STATUS_UNAVAILABLE.format(message=e))
            return False
        if st.get("ready"):
            return True
        installed = bool(st.get("dll_installed") and st.get("ifeo_configured"))
        if installed and not st.get("loaded"):
            self._stop_with(strings.HOOK_STEP_TITLE, strings.HOOK_REBOOT_REQUIRED)
            return False

        foreign = list(st.get("foreign_verifiers") or [])
        text = strings.HOOK_NOT_INSTALLED_Q
        if foreign:
            text += "\n\n" + strings.HOOK_FOREIGN_NOTE.format(dlls=", ".join(foreign))
        box = QMessageBox(self)
        box.setWindowTitle(strings.HOOK_STEP_TITLE)
        box.setText(text)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            self._step_label.setText(strings.APPLY_CANCELLED_BY_USER)
            self._cancel_btn.setEnabled(False)
            return False
        try:
            report = kernel.install_theme_hook(replace_foreign=bool(foreign))
        except Exception as e:
            log.exception("theme hook install")
            self._stop_with(strings.HOOK_INSTALL_FAILED, strings.HOOK_INSTALL_FAILED_TEXT.format(message=e))
            return False
        self._stop_with(
            strings.HOOK_STEP_TITLE,
            strings.HOOK_INSTALLED_REBOOT.format(snapshot=report.get("snapshot_id", "—")),
        )
        return False

    def _start_worker(self, confirm_warn: bool) -> None:
        # Родитель у QThread — гард из _LIVE_GUARDS, а не диалог: иначе закрытие
        # диалога во время загрузки убивало бы живой поток (и процесс).
        thread = QThread()
        worker = ApplyWorker(self._item, confirm_warn)
        self._thread = thread
        self._worker = worker  # держим ссылку: _on_cancel должен уметь попросить отмену
        _TaskGuard(thread, worker)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_progress)
        worker.done.connect(self._on_done)
        worker.error.connect(self._on_error)
        worker.done.connect(thread.quit)
        worker.error.connect(thread.quit)
        thread.finished.connect(self._on_thread_finished)
        thread.start()

    def _on_thread_finished(self) -> None:
        """Поток применения завершился: забыть ссылки и, если просили, закрыть диалог."""
        self._thread = None
        self._worker = None
        self._maybe_close()

    def _maybe_close(self) -> None:
        if not self._close_requested:
            return
        if (self._thread and self._thread.isRunning()) or (
            self._rollback_thread and self._rollback_thread.isRunning()
        ):
            return
        self._close_requested = False
        self.accept()

    def _on_progress(self, name: str, percent: int) -> None:
        self._step_label.setText(name)
        self._bar.setValue(percent)
        # Отмена честная только на стадии подготовки (скачивание): внутри
        # Rust-вызова ядро прервать нельзя, поэтому кнопка гаснет до 25%.
        self._cancel_btn.setEnabled(percent < 25)

    def _on_done(self, result: FlowResult) -> None:
        self._result = result
        self._bar.setValue(100)
        self._step_label.setText(strings.APPLY_SUCCESS)
        text = (
            f"{strings.APPLY_STEPS_PREFIX}: " + "; ".join(result.steps_done or ["—"])
            + f"\n{strings.APPLY_SNAPSHOT_PREFIX}: {result.snapshot_id}"
        )
        if result.warnings:
            text += f"\n\n{strings.APPLY_WARNINGS_PREFIX}:\n• " + "\n• ".join(result.warnings)
        self._message.setText(text)
        self._cancel_btn.setEnabled(False)
        self._rollback_btn.setVisible(True)
        self._close_btn.setEnabled(True)

    def _on_error(self, message: str, deny: bool) -> None:
        self._step_label.setText(strings.DENY_TITLE if deny else strings.APPLY_FAILED)
        self._message.setText(message)
        self._cancel_btn.setEnabled(False)
        self._bar.setValue(100)

    def _on_cancel(self) -> None:
        # Честная отмена: флаг читает загрузчик на каждом чанке. Воркер сам
        # завершится с ошибкой «загрузка отменена» и вернёт поток. Поток не
        # убиваем — QThread::quit() не прерывает выполняющийся run().
        if self._worker is not None and self._thread and self._thread.isRunning():
            self._worker.request_cancel()
            self._step_label.setText(strings.APPLY_CANCELLING)
            self._cancel_btn.setEnabled(False)

    def _on_rollback(self) -> None:
        """Откат одним кликом по snapshot_id последнего применения (в QThread)."""
        if not self._result:
            return
        if self._rollback_thread and self._rollback_thread.isRunning():
            return
        thread = QThread()
        worker = RollbackWorker(self._item.category, self._item.title, self._result.snapshot_id)
        self._rollback_thread = thread
        self._rollback_worker = worker
        _TaskGuard(thread, worker)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.done.connect(self._on_rollback_done)
        worker.error.connect(self._on_rollback_error)
        worker.done.connect(thread.quit)
        worker.error.connect(thread.quit)
        thread.finished.connect(self._on_rollback_finished)
        self._rollback_btn.setEnabled(False)
        thread.start()

    def _on_rollback_finished(self) -> None:
        self._rollback_thread = None
        self._rollback_worker = None
        self._maybe_close()

    def _on_rollback_done(self, report: dict[str, Any]) -> None:
        failures = report.get("failures", [])
        self._message.setText(
            strings.APPLY_ROLLBACK_DONE
            if not failures
            else f"{strings.APPLY_ROLLBACK_FAILED}: {failures}"
        )

    def _on_rollback_error(self, message: str) -> None:
        log.error("rollback: %s", message)
        self._message.setText(f"{strings.APPLY_ROLLBACK_ERROR}: {message}")
        self._rollback_btn.setEnabled(True)

    def _is_busy(self) -> bool:
        return bool(
            (self._thread and self._thread.isRunning())
            or (self._rollback_thread and self._rollback_thread.isRunning())
        )

    def reject(self) -> None:
        """Esc = «Закрыть»: пока поток жив, диалог не прячется, только просим отмену."""
        self.accept()

    def accept(self) -> None:
        """«Закрыть»/Esc: пока поток работает — не уничтожаем диалог, а просим воркер остановиться."""
        if self._closing:
            return
        if self._is_busy():
            self._close_requested = True
            self._on_cancel()
            if self._rollback_thread and self._rollback_thread.isRunning():
                self._step_label.setText(strings.APPLY_CANCELLING)
            return
        self._closing = True
        super().accept()

    def done(self, result: int) -> None:
        """Закрытие крестиком/Esc идёт через done(); без этого QThread падал бы при уничтожении диалога."""
        if self._is_busy():
            self._close_requested = True
            self._on_cancel()
            return
        super().done(result)
