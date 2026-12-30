"""Экран обновления: проверка релиза на GitHub, загрузка установщика, запуск.

Вся сеть и файловые операции — в QThread-воркерах: модальный диалог не должен
замирать на скачивании. Установщик запускается только после проверки SHA-256
(см. core/updater.py), затем приложение закрывается, чтобы Inno Setup мог
заменить файлы.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from assets import strings
from core import config, updater
from core.logger import get
from ui.threads import TaskGuard, is_running

log = get(__name__)


class _UpdateWorker(QObject):
    """Общая основа: работа в отдельном потоке + результат через сигналы."""

    finished = Signal(object)
    failed = Signal(str)


class CheckWorker(_UpdateWorker):
    """Проверка последнего релиза (сеть, короткий запрос)."""

    def __init__(self, repo: str, token: str) -> None:
        super().__init__()
        self._repo = repo
        self._token = token

    def run(self) -> None:
        try:
            self.finished.emit(updater.check_latest(self._repo, self._token))
        except updater.UpdateError as e:
            self.failed.emit(strings.kernel_message(str(e)))
        except Exception as e:  # поток не должен умирать молча
            log.exception("update check")
            self.failed.emit(strings.kernel_message(str(e)))


class DownloadWorker(_UpdateWorker):
    """Загрузка установщика с проверкой SHA-256."""

    progress = Signal(int, int)  # скачано, всего

    def __init__(self, asset: updater.Asset, dest: Path) -> None:
        super().__init__()
        self._asset = asset
        self._dest = dest

    def run(self) -> None:
        try:
            path = updater.download(
                self._asset,
                self._dest,
                progress=lambda done, total: self.progress.emit(done, total),
            )
            self.finished.emit(path)
        except updater.UpdateError as e:
            self.failed.emit(strings.kernel_message(str(e)))
        except Exception as e:
            log.exception("update download")
            self.failed.emit(strings.kernel_message(str(e)))


class UpdateDialog(QDialog):
    """Проверка обновлений и установка нового релиза."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._thread: QThread | None = None
        self._worker: Any = None
        self._release: updater.Release | None = None
        self._installer: Path | None = None
        self._closing_after_install = False
        self._stage = "check"
        self.setWindowTitle(strings.UPDATE_TITLE)
        self.setModal(True)
        self.setMinimumWidth(520)
        self._build()
        self._start_check()

    # ── построение ──────────────────────────────────────────────────────────
    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(12)

        title = QLabel(strings.UPDATE_TITLE)
        title.setObjectName("dialogTitle")
        lay.addWidget(title)

        self._version = QLabel(f"{strings.APP_NAME} v{strings.APP_VERSION}")
        self._version.setObjectName("stepLabel")
        lay.addWidget(self._version)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        self._bar.setObjectName("applyProgress")
        self._bar.setVisible(False)
        lay.addWidget(self._bar)

        self._message = QLabel("")
        self._message.setObjectName("dialogMessage")
        self._message.setWordWrap(True)
        lay.addWidget(self._message)

        self._notes = QLabel("")
        self._notes.setObjectName("sectionHint")
        self._notes.setWordWrap(True)
        self._notes.setVisible(False)
        lay.addWidget(self._notes)

        row = QHBoxLayout()
        self._page_btn = QPushButton(strings.UPDATE_OPEN_PAGE)
        self._page_btn.clicked.connect(self._open_page)
        self._page_btn.setVisible(False)
        row.addWidget(self._page_btn)
        row.addStretch(1)
        self._install_btn = QPushButton(strings.UPDATE_INSTALL)
        self._install_btn.setObjectName("primaryButton")
        self._install_btn.clicked.connect(self._on_install)
        self._install_btn.setVisible(False)
        row.addWidget(self._install_btn)
        self._close_btn = QPushButton(strings.APPLY_CLOSE)
        self._close_btn.clicked.connect(self.accept)
        row.addWidget(self._close_btn)
        lay.addLayout(row)

    # ── потоки ──────────────────────────────────────────────────────────────
    def _run(self, worker: QObject) -> None:
        thread = QThread()
        self._thread = thread
        self._worker = worker
        TaskGuard(thread, worker)
        # Пока идёт сеть, закрывать диалог нельзя: QThread не даст убить себя
        # посреди работы. Кнопка гаснет — вместо молчаливого игнора клика.
        self._close_btn.setEnabled(False)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)  # type: ignore[attr-defined]
        worker.finished.connect(self._on_finished)  # type: ignore[attr-defined]
        worker.failed.connect(self._on_failed)  # type: ignore[attr-defined]
        worker.finished.connect(thread.quit)  # type: ignore[attr-defined]
        worker.failed.connect(thread.quit)  # type: ignore[attr-defined]
        thread.finished.connect(self._on_thread_finished)
        thread.start()

    def _on_thread_finished(self) -> None:
        self._thread = None
        self._worker = None
        self._close_btn.setEnabled(True)

    def _busy(self) -> bool:
        return is_running(self._thread)

    # ── проверка ────────────────────────────────────────────────────────────
    def _start_check(self) -> None:
        self._stage = "check"
        self._message.setText(strings.UPDATE_CHECKING)
        cfg = config.load()
        self._run(CheckWorker(strings.APP_REPO, cfg.github_token))

    def _on_finished(self, value: Any) -> None:
        if isinstance(value, updater.Release):
            self._on_checked(value)
        elif isinstance(value, Path):
            self._on_downloaded(value)

    def _on_failed(self, message: str) -> None:
        self._bar.setVisible(False)
        template = (
            strings.UPDATE_DOWNLOAD_FAILED
            if self._stage == "download"
            else strings.UPDATE_FAILED
        )
        self._message.setText(template.format(message=strings.kernel_message(message)))
        if self._stage == "download":
            self._install_btn.setEnabled(True)
        else:
            self._install_btn.setVisible(False)

    def _on_checked(self, release: updater.Release) -> None:
        self._release = release
        if not updater.is_newer(release.version, strings.APP_VERSION):
            self._message.setText(strings.UPDATE_UP_TO_DATE.format(version=strings.APP_VERSION))
            return
        self._message.setText(
            strings.UPDATE_AVAILABLE.format(version=release.version, current=strings.APP_VERSION)
        )
        if release.notes:
            self._notes.setText(release.notes[:1200])
            self._notes.setVisible(True)
        if release.page_url:
            self._page_btn.setVisible(True)
        asset = release.setup_asset(_arch())
        if asset is None:
            self._message.setText(
                self._message.text() + "\n\n" + strings.UPDATE_NO_ASSET
            )
            return
        self._install_btn.setVisible(True)

    # ── установка ───────────────────────────────────────────────────────────
    def _on_install(self) -> None:
        if self._release is None:
            return
        asset = self._release.setup_asset(_arch())
        if asset is None:
            return
        dest = config.DOWNLOADS_DIR / asset.name
        self._stage = "download"
        self._install_btn.setEnabled(False)
        self._bar.setVisible(True)
        self._bar.setValue(0)
        self._message.setText(strings.UPDATE_DOWNLOADING)
        worker = DownloadWorker(asset, dest)
        worker.progress.connect(self._on_progress)
        self._run(worker)

    def _on_progress(self, done: int, total: int) -> None:
        if total > 0:
            self._bar.setValue(min(100, int(done * 100 / total)))

    def _on_downloaded(self, path: Path) -> None:
        self._installer = path
        self._bar.setValue(100)
        self._message.setText(strings.UPDATE_STARTED)
        self._launch_installer()

    def _launch_installer(self) -> None:
        """Запустить установщик в тихом режиме и закрыть приложение.

        Popen, а не os.startfile: путь с пробелами не ломается, и процесс
        установщика не умирает вместе с Veneer — Inno сам закроет приложение
        по `CloseApplications=yes`.
        """
        if self._installer is None or not self._installer.is_file():
            return
        args = [str(self._installer), "/SILENT", "/CLOSEAPPLICATIONS", "/NORESTART"]
        flags = 0
        if sys.platform == "win32":
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
                subprocess, "DETACHED_PROCESS", 0
            )
        try:
            subprocess.Popen(args, close_fds=True, creationflags=flags)
        except OSError as e:
            log.error("installer launch: %s", e)
            self._message.setText(strings.UPDATE_DOWNLOAD_FAILED.format(message=e))
            self._install_btn.setEnabled(True)
            return
        self._closing_after_install = True
        self.accept()

    def _open_page(self) -> None:
        if self._release and self._release.page_url:
            QDesktopServices.openUrl(QUrl(self._release.page_url))

    # ── закрытие ────────────────────────────────────────────────────────────
    def accept(self) -> None:
        if self._busy() and not self._closing_after_install:
            return  # ждём поток: иначе QThread убьют под живой работой
        super().accept()

    def reject(self) -> None:
        if self._busy() and not self._closing_after_install:
            return
        super().reject()


def _arch() -> str:
    """Архитектура для выбора ассета: у Veneer сборки только x64."""
    return "x64"
