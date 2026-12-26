"""Главное окно: шапка (статус ядра, переключатель темы), вкладки каталога,
строка состояния с последней записью журнала.

Сеть и тяжёлые операции — в QThread-воркерах, UI-поток никогда не блокируется.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
from PySide6.QtCore import QObject, QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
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
from catalog.models import CATEGORIES
from core import config, journal, kernel, updater
from core.config import Config
from core.logger import get
from crawler import ALL_CRAWLERS
from ui import palettes as palette_mod
from ui.about_dialog import AboutDialog
from ui.apply_dialog import ApplyDialog
from ui.card import CardGrid, CardWidget
from ui.snapshots_tab import SnapshotsTab
from ui.theme import SystemThemeWatcher, apply_theme, resolve_mode, swatch_icon
from ui.update_dialog import CheckWorker, UpdateDialog

log = get(__name__)

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"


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
            cfg.palette,
        )
        if cfg.theme_mode == "system":
            self._watcher.start()
        if cfg.check_updates:
            self._start_silent_update_check()

    # ── построение ──────────────────────────────────────────────────────────
    def _qapp(self) -> QApplication:
        app = QApplication.instance()
        assert isinstance(app, QApplication), "QApplication должен существовать до создания MainWindow"
        return app

    def _build_header(self) -> None:
        header = QFrame()
        header.setObjectName("header")
        lay = QHBoxLayout(header)
        lay.setContentsMargins(16, 8, 16, 8)
        lay.setSpacing(10)

        logo_path = ASSETS_DIR / "icons" / "app.ico"
        if logo_path.exists():
            logo = QLabel()
            logo.setObjectName("logo")
            logo.setFixedSize(34, 34)
            logo.setPixmap(QIcon(str(logo_path)).pixmap(QSize(34, 34)))
            lay.addWidget(logo)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(0)
        title = QLabel("Veneer")
        title.setObjectName("appTitle")
        title_col.addWidget(title)
        subtitle = QLabel(strings.APP_SUBTITLE)
        subtitle.setObjectName("appSubtitle")
        title_col.addWidget(subtitle)
        lay.addLayout(title_col)

        lay.addSpacing(8)
        self._kernel_badge = QLabel(
            strings.HEADER_KERNEL_OK if kernel.KERNEL_AVAILABLE else strings.HEADER_KERNEL_DOWN
        )
        self._kernel_badge.setObjectName("kernelBadgeOk" if kernel.KERNEL_AVAILABLE else "kernelBadgeDown")
        lay.addWidget(self._kernel_badge)
        lay.addStretch(1)

        palette_label = QLabel(strings.HEADER_PALETTE_LABEL)
        palette_label.setObjectName("headerLabel")
        lay.addWidget(palette_label)
        self._palette_combo = QComboBox()
        for key in palette_mod.PALETTE_ORDER:
            self._palette_combo.addItem(strings.PALETTES.get(key, key), key)
        self._palette_combo.setToolTip(strings.PALETTE_TOOLTIP)
        self._populate_palette_icons()
        self._palette_combo.setCurrentIndex(
            max(0, self._palette_combo.findData(self._cfg.palette))
        )
        self._palette_combo.currentIndexChanged.connect(self._on_palette_change)
        lay.addWidget(self._palette_combo)

        lang_label = QLabel(strings.HEADER_LANGUAGE_LABEL)
        lang_label.setObjectName("headerLabel")
        lay.addWidget(lang_label)
        self._lang_combo = QComboBox()
        for key in ("system", "ru", "en"):
            self._lang_combo.addItem(strings.LANGUAGES.get(key, key), key)
        self._lang_combo.setCurrentIndex(max(0, self._lang_combo.findData(self._cfg.language)))
        self._lang_combo.currentIndexChanged.connect(self._on_language_change)
        lay.addWidget(self._lang_combo)
        self._lang_restart_hint = False

        lay.addSpacing(6)
        self._segmented = self._build_theme_segment()
        lay.addWidget(self._segmented)

        about_btn = QPushButton("i")
        about_btn.setObjectName("iconButton")
        about_btn.setFixedSize(30, 30)
        about_btn.setToolTip(strings.ABOUT_BUTTON)
        about_btn.setAccessibleName(strings.ABOUT_BUTTON)
        about_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        about_btn.clicked.connect(self._open_about)
        lay.addWidget(about_btn)

        update_btn = QPushButton("↻")
        update_btn.setObjectName("iconButton")
        update_btn.setFixedSize(30, 30)
        update_btn.setToolTip(strings.UPDATE_CHECK_BUTTON)
        update_btn.setAccessibleName(strings.UPDATE_CHECK_BUTTON)
        update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        update_btn.clicked.connect(self._open_update)
        lay.addWidget(update_btn)

        header.setFixedHeight(64)
        self._header = header

    def _populate_palette_icons(self) -> None:
        """Кружки-свотчи палитр (для текущего режима темы)."""
        mode = resolve_mode(self._cfg.theme_mode, self._watcher.current_is_light())
        for i in range(self._palette_combo.count()):
            key = self._palette_combo.itemData(i)
            self._palette_combo.setItemIcon(i, swatch_icon(key, mode, 12))

    def _build_theme_segment(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("segmented")
        row = QHBoxLayout(frame)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(2)
        self._theme_group = QButtonGroup(self)
        self._theme_group.setExclusive(True)
        self._theme_buttons: dict[str, QPushButton] = {}
        for key in ("light", "dark", "system"):
            btn = QPushButton(strings.THEME_MODES[key])
            btn.setObjectName("segButton")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setChecked(key == self._cfg.theme_mode)
            btn.clicked.connect(lambda _checked=False, k=key: self._set_theme_mode(k))
            self._theme_group.addButton(btn)
            self._theme_buttons[key] = btn
            row.addWidget(btn)
        return frame

    # ── тема и палитра ──────────────────────────────────────────────────────
    def _apply_current_theme(self) -> None:
        mode = resolve_mode(self._cfg.theme_mode, self._watcher.current_is_light())
        apply_theme(self._qapp(), mode, self._cfg.accent_color, self._cfg.palette)
        self._populate_palette_icons()

    def _set_theme_mode(self, mode: str) -> None:
        self._cfg.theme_mode = mode
        config.save(self._cfg)
        self._apply_current_theme()
        if mode == "system":
            self._watcher.start()
        else:
            self._watcher.stop()

    def _on_palette_change(self, index: int) -> None:
        key = self._palette_combo.itemData(index)
        if not key or key == self._cfg.palette:
            return
        self._cfg.palette = key
        config.save(self._cfg)
        self._apply_current_theme()

    def _on_language_change(self, index: int) -> None:
        """Язык сохраняется в конфиг; подписи уже построены — скажем о перезапуске."""
        key = self._lang_combo.itemData(index)
        if not key or key == self._cfg.language:
            return
        self._cfg.language = key
        config.save(self._cfg)
        self._lang_restart_hint = True
        self.statusBar().showMessage(strings.LANGUAGE_RESTART_HINT, 15000)

    def _build_tabs(self) -> None:
        self._tabs = QTabWidget()
        self._tabs.setObjectName("mainTabs")
        self._grids: dict[str, CardGrid] = {}
        for cat in CATEGORIES:
            grid = CardGrid(cat, self._db, self._open_apply)
            self._grids[cat] = grid
            wrap = self._wrap_category_tab(cat, grid)
            self._tabs.addTab(wrap, strings.TAB_NAMES.get(cat, cat))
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

    def _open_about(self) -> None:
        dlg = AboutDialog(self)
        dlg.exec()
        dlg.deleteLater()

    def _open_update(self) -> None:
        dlg = UpdateDialog(self)
        dlg.exec()
        dlg.deleteLater()

    def _start_silent_update_check(self) -> None:
        """Тихая проверка обновлений при старте: только строка в статусбаре.

        Модальных окон на старте нет — если сети нет или GitHub молчит, обновление
        просто не всплывает. Явная проверка доступна кнопкой ↻ в шапке.
        """
        self._update_thread = QThread(self)
        worker = CheckWorker(strings.APP_REPO, self._cfg.github_token)
        self._update_worker = worker
        worker.moveToThread(self._update_thread)
        self._update_thread.started.connect(worker.run)
        worker.finished.connect(self._on_silent_update_result)
        worker.failed.connect(lambda _msg: None)  # тихо: нет сети — не беда
        worker.finished.connect(self._update_thread.quit)
        worker.failed.connect(self._update_thread.quit)
        self._update_thread.start()

    def _on_silent_update_result(self, release: Any) -> None:
        if not isinstance(release, updater.Release):
            return
        if updater.is_newer(release.version, strings.APP_VERSION):
            self.statusBar().showMessage(
                strings.UPDATE_AVAILABLE_HINT.format(version=release.version), 20000
            )

    def _on_system_theme_change(self, light: bool) -> None:
        if self._cfg.theme_mode == "system":
            apply_theme(
                self._qapp(),
                "light" if light else "dark",
                self._cfg.accent_color,
                self._cfg.palette,
            )
            self._populate_palette_icons()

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
        for thread in (self._thread, getattr(self, "_update_thread", None)):
            if thread is not None and thread.isRunning():
                thread.quit()
                thread.wait(3000)
        self._db.close()
        super().closeEvent(event)
