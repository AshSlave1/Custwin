"""Главное окно: шапка (статус ядра, переключатель темы), вкладки каталога,
строка состояния с последней записью журнала.

Сеть и тяжёлые операции — в QThread-воркерах, UI-поток никогда не блокируется.
"""
from __future__ import annotations

import asyncio
from typing import Any

import httpx
from PySide6.QtCore import QObject, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from assets import strings
from availability.checker import check_sources
from catalog.db import CatalogDb
from catalog.models import CATEGORIES, CATEGORY_RU
from core import config, journal, kernel
from core.config import Config
from core.logger import get
from crawler import ALL_CRAWLERS
from ui.apply_dialog import ApplyDialog
from ui.card import CardGrid, CardWidget
from ui.snapshots_tab import SnapshotsTab
from ui.theme import SystemThemeWatcher, apply_theme, resolve_mode

log = get(__name__)


class CrawlWorker(QObject):
    """Воркер: availability-check → краулеры → SQLite (в отдельном потоке)."""

    finished = Signal(dict)  # source → число добавленных карточек
    failed = Signal(str)

    def __init__(self, db_path: object) -> None:
        super().__init__()
        self._db_path = db_path

    def run(self) -> None:
        """Точка входа потока."""
        try:
            log.info("[worker] стартую краулинг")
            result = asyncio.run(self._crawl())
            log.info("[worker] закончен: %s", result)
            self.finished.emit(result)
        except Exception as e:  # поток не должен умирать молча
            log.exception("[worker] ОШИБКА")
            self.failed.emit(str(e))

    async def _crawl(self) -> dict[str, int]:
        cfg = config.load()
        sources = {cls.name: cls.ping_url for cls in ALL_CRAWLERS}
        timeouts = {"deviantart": cfg.sources.deviantart_timeout_sec}
        statuses = await check_sources(sources, timeouts=timeouts)

        db = CatalogDb(self._db_path)  # type: ignore[arg-type]
        report: dict[str, int] = {}
        try:
            for name, st in statuses.items():
                db.set_source_status(name, st.available, st.latency_ms, st.note)
            async with httpx.AsyncClient() as client:
                for cls in ALL_CRAWLERS:
                    status = statuses.get(cls.name)
                    if status is None or not status.available:
                        report[cls.name] = -1  # пропущен (unavailable)
                        continue
                    try:
                        crawler = cls()
                        items = await crawler.fetch_items(client)
                        for it in items:
                            it.source_status = "ok" if statuses[cls.name].available else "unavailable"
                        report[cls.name] = db.upsert_items(items)
                    except Exception:
                        report[cls.name] = -1
        finally:
            db.close()
        return report


class MainWindow(QMainWindow):
    """Главное окно приложения."""

    def __init__(self, cfg: Config) -> None:
        super().__init__()
        self._cfg = cfg
        self.setWindowTitle(strings.APP_TITLE)
        self.resize(1180, 760)

        self._db = CatalogDb()
        self._watcher = SystemThemeWatcher(cfg, self._on_system_theme_change)
        self._thread: QThread | None = None

        self._build_header()
        self._build_tabs()
        self.setStatusBar(QStatusBar())
        self._refresh_statusbar()
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._header)
        lay.addWidget(self._tabs, 1)
        self.setCentralWidget(central)

        apply_theme(
            self._qapp(),
            resolve_mode(cfg.theme_mode, self._watcher.current_is_light()),
            cfg.accent_color,
        )
        if cfg.theme_mode == "system":
            self._watcher.start()

    # ── построение ──────────────────────────────────────────────────────────
    def _qapp(self) -> QApplication:
        app = QApplication.instance()
        assert isinstance(app, QApplication), "QApplication должен существовать до создания MainWindow"
        return app

    def _build_header(self) -> None:
        header = QFrame()
        header.setObjectName("header")
        lay = QHBoxLayout(header)
        lay.setContentsMargins(16, 10, 16, 10)

        title = QLabel("CustMgr")
        title.setObjectName("appTitle")
        lay.addWidget(title)

        self._kernel_badge = QLabel(
            strings.HEADER_KERNEL_OK if kernel.KERNEL_AVAILABLE else strings.HEADER_KERNEL_DOWN
        )
        self._kernel_badge.setObjectName("kernelBadgeOk" if kernel.KERNEL_AVAILABLE else "kernelBadgeDown")
        lay.addWidget(self._kernel_badge)
        lay.addStretch(1)

        lay.addWidget(QLabel(strings.THEME_MODES["light"] + " / " + strings.THEME_MODES["dark"] + ":"))
        self._theme_combo = QComboBox()
        for key, label in strings.THEME_MODES.items():
            self._theme_combo.addItem(label, key)
        idx = list(strings.THEME_MODES).index(self._cfg.theme_mode)
        self._theme_combo.setCurrentIndex(idx)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_mode_change)
        lay.addWidget(self._theme_combo)
        header.setFixedHeight(56)
        self._header = header

    def _build_tabs(self) -> None:
        self._tabs = QTabWidget()
        self._tabs.setObjectName("mainTabs")
        self._grids: dict[str, CardGrid] = {}
        for cat in CATEGORIES:
            grid = CardGrid(cat, self._db, self._open_apply)
            self._grids[cat] = grid
            wrap = self._wrap_category_tab(cat, grid)
            self._tabs.addTab(wrap, CATEGORY_RU.get(cat, cat))
        self._tabs.addTab(SnapshotsTab(), strings.TAB_NAMES["snapshots"])

    def _wrap_category_tab(self, cat: str, grid: CardGrid) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 16, 16, 8)

        bar = QHBoxLayout()
        search = QLineEdit()
        search.setPlaceholderText(strings.SEARCH_PLACEHOLDER)
        search.textChanged.connect(grid.set_search)
        bar.addWidget(search, 1)

        refresh = QPushButton(strings.CRAWL_BUTTON)
        refresh.setObjectName("primaryButton")
        refresh.clicked.connect(self._start_crawl)
        bar.addWidget(refresh)
        lay.addLayout(bar)

        lay.addWidget(grid, 1)
        return page

    # ── действия ────────────────────────────────────────────────────────────
    def _start_crawl(self) -> None:
        if self._thread and self._thread.isRunning():
            return
        self._thread = QThread(self)
        worker = CrawlWorker(config.DB_PATH)
        self._worker = worker  # держим ссылку, иначе Python его удалит
        worker.moveToThread(self._thread)
        self._thread.started.connect(worker.run)
        worker.finished.connect(self._on_crawl_done)
        worker.failed.connect(
            lambda msg: self.statusBar().showMessage(strings.CRAWL_FAILED.format(message=msg), 15000)
        )
        worker.finished.connect(self._thread.quit)
        worker.failed.connect(self._thread.quit)
        self._thread.start()
        self.statusBar().showMessage(strings.CRAWL_RUNNING, 10000)

    def _on_crawl_done(self, report: dict[str, int]) -> None:
        total = sum(n for n in report.values() if n > 0)
        skipped = [name for name, n in report.items() if n == -1]
        msg = strings.CRAWL_DONE.format(total=total)
        if skipped:
            msg += strings.CRAWL_SKIPPED + ", ".join(skipped)
        self.statusBar().showMessage(msg, 15000)
        for grid in self._grids.values():
            grid.reload()
        self._refresh_statusbar()

    def _open_apply(self, card: CardWidget) -> None:
        if not kernel.KERNEL_AVAILABLE:
            self.statusBar().showMessage(strings.HEADER_KERNEL_DOWN, 10000)
            return
        dlg = ApplyDialog(card.item, self)
        dlg.exec()
        dlg.deleteLater()  # иначе каждый диалог навсегда остаётся ребёнком главного окна
        self._refresh_statusbar()

    def _on_theme_mode_change(self, index: int) -> None:
        mode = self._theme_combo.itemData(index)
        self._cfg.theme_mode = mode
        config.save(self._cfg)
        system_light = self._watcher.current_is_light()
        apply_theme(self._qapp(), resolve_mode(mode, system_light), self._cfg.accent_color)
        if mode == "system":
            self._watcher.start()
        else:
            self._watcher.stop()

    def _on_system_theme_change(self, light: bool) -> None:
        if self._cfg.theme_mode == "system":
            apply_theme(self._qapp(), "light" if light else "dark", self._cfg.accent_color)

    def _refresh_statusbar(self) -> None:
        last = journal.read_last(1)
        if last:
            e = last[-1]
            self.statusBar().showMessage(
                strings.JOURNAL_STATUS.format(
                    action=e.action,
                    category=e.category,
                    title=e.title,
                    status=e.status,
                    snapshot=e.snapshot_id,
                )
            )
        elif kernel.KERNEL_AVAILABLE:
            self.statusBar().showMessage(strings.HEADER_KERNEL_OK)

    def open_url(self, url: str) -> None:
        """Открыть ссылку в браузере (карточка → источник)."""
        QDesktopServices.openUrl(QUrl(url))

    def closeEvent(self, event: Any) -> None:  # noqa: N802 (Qt-имя)
        self._watcher.stop()
        if self._thread and self._thread.isRunning():
            self._thread.quit()
            self._thread.wait(3000)
        self._db.close()
        super().closeEvent(event)
