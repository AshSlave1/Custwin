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
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from assets import strings
from availability.checker import check_sources
from catalog.db import CatalogDb
from catalog.models import CATEGORIES, CatalogItem
from core import config, diagnostics, journal, kernel, updater
from core.config import Config
from core.logger import get
from crawler import build_crawlers, missing_settings
from packages.resolve import BUILDERS as PACKAGE_BUILDERS
from packages.resolve import resolve_local
from ui import palettes as palette_mod
from ui.about_dialog import AboutDialog
from ui.apply_dialog import ApplyDialog, RollbackWorker
from ui.card import CardGrid, CardWidget
from ui.presets_tab import PresetsTab
from ui.snapshots_tab import SnapshotsTab
from ui.theme import SystemThemeWatcher, apply_theme, resolve_mode, swatch_icon
from ui.threads import TaskGuard, is_running, wait_all, wait_thread
from ui.update_dialog import CheckWorker, UpdateDialog

log = get(__name__)

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"

#: Ключ фильтра в панели каталога → поле Config (3.8).
_VIEW_CFG_FIELDS: dict[str, str] = {
    "sort": "catalog_sort",
    "os": "catalog_os_filter",
    "link": "catalog_link_filter",
    "source": "catalog_source_filter",
    "installed": "catalog_installed_filter",
}
#: Гридное имя параметра set_view() для каждого ключа панели.
_VIEW_GRID_KWARG: dict[str, str] = {
    "sort": "sort",
    "os": "os_filter",
    "link": "link_filter",
    "source": "source",
    "installed": "installed_filter",
}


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
            self.failed.emit(strings.kernel_message(str(e)))

    async def _crawl(self) -> dict[str, int]:
        cfg = config.load()
        crawlers = build_crawlers(cfg)
        missing = missing_settings(cfg)
        skipped = {name: ", ".join(keys) for name, keys in missing.items()}
        runnable = [c for c in crawlers if c.name not in skipped]
        sources = {c.name: c.ping_url for c in runnable}
        timeouts = {"deviantart": cfg.sources.deviantart_timeout_sec}
        statuses = await check_sources(sources, timeouts=timeouts)

        db = CatalogDb(self._db_path)  # type: ignore[arg-type]
        report: dict[str, int] = {}
        try:
            for name, fields in skipped.items():
                db.set_source_status(
                    name, False, -1, strings.SOURCE_NOT_CONFIGURED.format(fields=fields)
                )
                report[name] = -1  # пропущен: не настроен в config.json
            for name, st in statuses.items():
                db.set_source_status(name, st.available, st.latency_ms, st.note)
            async with httpx.AsyncClient() as client:
                for crawler in runnable:
                    status = statuses.get(crawler.name)
                    if status is None or not status.available:
                        report[crawler.name] = -1  # пропущен (unavailable)
                        continue
                    try:
                        items = await crawler.fetch_items(client)
                        for it in items:
                            it.source_status = "ok" if status.available else "unavailable"
                        report[crawler.name] = db.upsert_items(items)
                    except Exception:
                        report[crawler.name] = -1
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
        self._rollback_thread: QThread | None = None
        self._rollback_worker: Any = None
        self._removing_card: CardWidget | None = None
        self._rollback_title = ""

        self._build_header()
        self._build_tabs()
        self._install_shortcuts()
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

        diag_btn = QPushButton("⤓")
        diag_btn.setObjectName("iconButton")
        diag_btn.setFixedSize(30, 30)
        diag_btn.setToolTip(strings.DIAG_EXPORT_BUTTON)
        diag_btn.setAccessibleName(strings.DIAG_EXPORT_BUTTON)
        diag_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        diag_btn.clicked.connect(self._export_diagnostics)
        lay.addWidget(diag_btn)

        rollback_last_btn = QPushButton("↶")
        rollback_last_btn.setObjectName("iconButton")
        rollback_last_btn.setFixedSize(30, 30)
        rollback_last_btn.setToolTip(strings.ROLLBACK_LAST_BUTTON)
        rollback_last_btn.setAccessibleName(strings.ROLLBACK_LAST_BUTTON)
        rollback_last_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        rollback_last_btn.clicked.connect(self._rollback_last)
        lay.addWidget(rollback_last_btn)

        file_btn = QPushButton("＋")
        file_btn.setObjectName("iconButton")
        file_btn.setFixedSize(30, 30)
        file_btn.setToolTip(strings.FILE_INSTALL_BUTTON)
        file_btn.setAccessibleName(strings.FILE_INSTALL_BUTTON)
        file_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        file_btn.clicked.connect(self._open_file_install)
        lay.addWidget(file_btn)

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

    def _install_shortcuts(self) -> None:
        """Ctrl+F — фокус в поиск текущей вкладки; Ctrl+1..9 — переключение вкладок."""
        focus = QShortcut(QKeySequence(strings.SHORTCUT_FOCUS_SEARCH), self)
        focus.activated.connect(self._focus_search)
        self._shortcut_focus_search = focus
        for index in range(min(self._tabs.count(), 9)):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index + 1}"), self)
            shortcut.activated.connect(
                lambda idx=index: self._tabs.setCurrentIndex(idx)
            )

    def _focus_search(self) -> None:
        """Поставить фокус в строку поиска вкладки каталога (если она активна)."""
        widget = self._tabs.currentWidget()
        edits = getattr(self, "_search_edits", {})
        for edit in edits.values():
            if edit is not None and widget is not None and edit.parent() is widget:
                edit.setFocus()
                edit.selectAll()
                return
        # Вкладка обёрнута в QWidget страницы — ищем по принадлежности к странице.
        for edit in edits.values():
            if edit is not None and edit.isVisible():
                edit.setFocus()
                edit.selectAll()
                return

    def _build_tabs(self) -> None:
        self._tabs = QTabWidget()
        self._tabs.setObjectName("mainTabs")
        self._grids: dict[str, CardGrid] = {}
        self._view_combos: dict[str, dict[str, QComboBox]] = {}
        self._search_edits: dict[str, QLineEdit] = {}
        view = self._view_from_cfg()
        for cat in CATEGORIES:
            grid = CardGrid(cat, self._db, self._open_apply, self._remove_item, view=view)
            self._grids[cat] = grid
            wrap = self._wrap_category_tab(cat, grid)
            self._tabs.addTab(wrap, strings.TAB_NAMES.get(cat, cat))
        self._tabs.addTab(self._build_taskbar_tab(), strings.TAB_NAMES["taskbar"])
        self._snapshots_tab = SnapshotsTab()
        self._snapshots_tab.restored.connect(self._on_snapshots_restored)
        self._tabs.addTab(self._snapshots_tab, strings.TAB_NAMES["snapshots"])
        self._presets_tab = PresetsTab()
        self._presets_tab.applied.connect(self._on_snapshots_restored)
        self._tabs.addTab(self._presets_tab, strings.TAB_NAMES["presets"])

    def _build_taskbar_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 20, 20, 12)
        lay.setSpacing(10)

        title = QLabel(strings.TASKBAR_TWEAKS_TITLE)
        title.setObjectName("sectionTitle")
        lay.addWidget(title)
        description = QLabel(strings.TASKBAR_TWEAKS_DESC)
        description.setWordWrap(True)
        lay.addWidget(description)

        self._taskbar_checks: dict[str, QCheckBox] = {}
        for name, label in (
            ("small_icons", strings.TASKBAR_SMALL_ICONS),
            ("glom_always", strings.TASKBAR_GLOM_ALWAYS),
            ("transparency", strings.TASKBAR_TRANSPARENCY),
            ("show_seconds", strings.TASKBAR_SHOW_SECONDS),
        ):
            check = QCheckBox(label)
            self._taskbar_checks[name] = check
            lay.addWidget(check)

        self._taskbar_apply_btn = QPushButton(strings.TASKBAR_APPLY)
        self._taskbar_apply_btn.setObjectName("primaryButton")
        self._taskbar_apply_btn.setEnabled(kernel.KERNEL_AVAILABLE)
        self._taskbar_apply_btn.clicked.connect(self._apply_taskbar_tweaks)
        lay.addWidget(self._taskbar_apply_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self._taskbar_dry_run_btn = QPushButton(strings.TASKBAR_DRY_RUN)
        self._taskbar_dry_run_btn.clicked.connect(self._dry_run_taskbar_tweaks)
        lay.addWidget(self._taskbar_dry_run_btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)
        return page

    def _apply_taskbar_tweaks(self) -> None:
        if not kernel.KERNEL_AVAILABLE:
            self.statusBar().showMessage(strings.HEADER_KERNEL_DOWN, 8000)
            return
        try:
            for name, check in self._taskbar_checks.items():
                kernel.apply("taskbar", name=name, value=int(check.isChecked()))
        except Exception as exc:
            self.statusBar().showMessage(strings.TASKBAR_FAILED.format(message=str(exc)), 10000)
            return
        self.statusBar().showMessage(strings.TASKBAR_APPLIED, 8000)

    def _dry_run_taskbar_tweaks(self) -> None:
        if not kernel.KERNEL_AVAILABLE:
            self.statusBar().showMessage(strings.HEADER_KERNEL_DOWN, 8000)
            return
        try:
            plans = [
                kernel.plan_taskbar_tweak(name, int(check.isChecked()))
                for name, check in self._taskbar_checks.items()
            ]
        except Exception as exc:
            self.statusBar().showMessage(strings.TASKBAR_FAILED.format(message=str(exc)), 10000)
            return
        steps: list[str] = sum((plan.get("steps_done", []) for plan in plans), [])
        self.statusBar().showMessage(f"{strings.TASKBAR_PLAN_READY} {'; '.join(steps)}", 10000)

    def _on_snapshots_restored(self) -> None:
        """Откат из вкладки «Снапшоты» тоже меняет статус карточек."""
        self._refresh_grid_states()
        self._refresh_statusbar()

    def _view_from_cfg(self) -> dict[str, str]:
        """Текущий вид каталога из конфига (3.8)."""
        return {key: str(getattr(self._cfg, field)) for key, field in _VIEW_CFG_FIELDS.items()}

    def _make_view_combo(
        self,
        parent_layout: Any,
        label: str,
        choices: dict[str, str],
        *,
        tooltip: str = "",
        current: str = "",
    ) -> QComboBox:
        """Подпись + QComboBox с (текст, значение); возвращает комбобокс."""
        caption = QLabel(label)
        caption.setObjectName("headerLabel")
        parent_layout.addWidget(caption)
        combo = QComboBox()
        for value, text in choices.items():
            combo.addItem(text, value)
        combo.setCurrentIndex(max(0, combo.findData(current)))
        if tooltip:
            combo.setToolTip(tooltip)
        parent_layout.addWidget(combo)
        return combo

    def _wrap_category_tab(self, cat: str, grid: CardGrid) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 16, 16, 8)

        bar = QHBoxLayout()
        search = QLineEdit()
        search.setPlaceholderText(strings.SEARCH_PLACEHOLDER)
        search.setToolTip(strings.SHORTCUT_FOCUS_SEARCH_HINT)
        search.textChanged.connect(grid.set_search)
        bar.addWidget(search, 1)
        if not hasattr(self, "_search_edits"):
            self._search_edits = {}
        self._search_edits[cat] = search

        refresh = QPushButton(strings.CRAWL_BUTTON)
        refresh.setObjectName("primaryButton")
        refresh.clicked.connect(self._start_crawl)
        bar.addWidget(refresh)
        from_file = QPushButton(strings.FILE_INSTALL_BUTTON)
        from_file.setToolTip(strings.FILE_INSTALL_TITLE)
        from_file.clicked.connect(self._open_file_install)
        bar.addWidget(from_file)
        lay.addLayout(bar)

        # 3.8: сортировка и фильтры каталога (единые для всех вкладок, в конфиге).
        filters = QHBoxLayout()
        filters.setSpacing(8)
        view = self._view_from_cfg()
        combos: dict[str, QComboBox] = {}
        combos["sort"] = self._make_view_combo(
            filters, strings.CATALOG_SORT_LABEL, strings.CATALOG_SORT,
            current=view["sort"],
        )
        combos["os"] = self._make_view_combo(
            filters, strings.CATALOG_OS_LABEL, strings.CATALOG_OS_FILTER,
            current=view["os"],
        )
        combos["link"] = self._make_view_combo(
            filters, strings.CATALOG_LINK_LABEL, strings.CATALOG_LINK_FILTER,
            current=view["link"],
        )
        combos["source"] = self._make_view_combo(
            filters, strings.CATALOG_SOURCE_LABEL, self._source_choices(cat),
            current=view["source"],
        )
        combos["installed"] = self._make_view_combo(
            filters, strings.CATALOG_INSTALLED_LABEL, strings.CATALOG_INSTALLED_FILTER,
            current=view["installed"],
        )
        reset = QPushButton(strings.CATALOG_FILTERS_RESET)
        reset.setObjectName("ghostButton")
        reset.clicked.connect(lambda: self._reset_catalog_filters())
        filters.addWidget(reset)
        filters.addStretch(1)
        lay.addLayout(filters)
        for key, combo in combos.items():
            combo.currentIndexChanged.connect(
                lambda index, key=key, combo=combo: self._on_view_change(
                    key, combo.itemData(index)
                )
            )
        self._view_combos[cat] = combos

        lay.addWidget(grid, 1)
        return page

    def _source_choices(self, cat: str) -> dict[str, str]:
        """Значения фильтра по источнику: «все» + реальные источники категории."""
        choices: dict[str, str] = {"": strings.CATALOG_SOURCE_ANY}
        try:
            names = self._db.sources(cat)
        except Exception as e:  # БД может быть занята/недоступна — фильтр не ломаем
            log.warning("sources(%s): %s", cat, e)
            names = []
        for name in names:
            choices[name] = name
        current = self._cfg.catalog_source_filter
        if current and current not in choices:
            choices[current] = current
        return choices

    def _sync_view_combos(self, key: str, value: str) -> None:
        """Подставить значение во все комбобоксы этого ключа без сигналов."""
        for combos in getattr(self, "_view_combos", {}).values():
            combo = combos.get(key)
            if combo is None:
                continue
            idx = combo.findData(value)
            if idx >= 0 and combo.currentIndex() != idx:
                combo.blockSignals(True)
                combo.setCurrentIndex(idx)
                combo.blockSignals(False)

    def _apply_view(self, key: str, value: str) -> None:
        """Применить изменение вида всем вкладкам и сохранить в конфиг."""
        field = _VIEW_CFG_FIELDS[key]
        if getattr(self._cfg, field) == value:
            return
        setattr(self._cfg, field, value)
        config.save(self._cfg)
        self._sync_view_combos(key, value)
        kwarg = _VIEW_GRID_KWARG[key]
        for grid in getattr(self, "_grids", {}).values():
            grid.set_view(**{kwarg: value})

    def _on_view_change(self, key: str, value: Any) -> None:
        if not isinstance(value, str):
            return
        self._apply_view(key, value)

    def _reset_catalog_filters(self) -> None:
        """Сбросить фильтры (сортировка остаётся) — и в конфиге, и во всех вкладках."""
        defaults = {"os": "any", "link": "any", "source": "", "installed": "any"}
        changed = False
        for key, value in defaults.items():
            field = _VIEW_CFG_FIELDS[key]
            if getattr(self._cfg, field) != value:
                setattr(self._cfg, field, value)
                changed = True
            self._sync_view_combos(key, value)
        for grid in getattr(self, "_grids", {}).values():
            grid.set_view(
                os_filter="any",
                link_filter="any",
                source="",
                installed_filter="any",
            )
        if changed:
            config.save(self._cfg)

    # ── действия ────────────────────────────────────────────────────────────
    def _start_crawl(self) -> None:
        if is_running(self._thread):
            return
        self._thread = QThread()
        worker = CrawlWorker(config.DB_PATH)
        self._worker = worker  # держим ссылку, иначе Python его удалит
        TaskGuard(self._thread, worker)  # поток переживает закрытие окна
        worker.moveToThread(self._thread)
        self._thread.started.connect(worker.run)
        worker.finished.connect(self._on_crawl_done)
        worker.failed.connect(
            lambda msg: self.statusBar().showMessage(
                strings.CRAWL_FAILED.format(message=strings.kernel_message(msg)), 15000
            )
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
        for cat, combos in getattr(self, "_view_combos", {}).items():
            source_combo = combos.get("source")
            if source_combo is not None:
                current = self._cfg.catalog_source_filter
                source_combo.blockSignals(True)
                source_combo.clear()
                for value, text in self._source_choices(cat).items():
                    source_combo.addItem(text, value)
                source_combo.setCurrentIndex(max(0, source_combo.findData(current)))
                source_combo.blockSignals(False)
        self._refresh_statusbar()

    def _export_diagnostics(self) -> None:
        """Экспорт диагностики кнопкой: JSON в загрузки + путь в статусбар."""
        try:
            path = diagnostics.export_diagnostics(diagnostics.default_export_path(), self._cfg, self._db)
        except Exception as e:
            log.error("diagnostics export: %s", e)
            self.statusBar().showMessage(
                strings.DIAG_EXPORT_FAILED.format(message=str(e)), 15000
            )
            return
        self.statusBar().showMessage(strings.DIAG_EXPORTED.format(path=path), 15000)

    def _rollback_last(self) -> None:
        """Откатить последнее успешное изменение из журнала (одной кнопкой)."""
        if not kernel.KERNEL_AVAILABLE:
            self.statusBar().showMessage(strings.HEADER_KERNEL_DOWN, 10000)
            return
        entry = journal.last_apply()
        if entry is None:
            self.statusBar().showMessage(strings.ROLLBACK_LAST_NOTHING, 8000)
            return
        if is_running(self._rollback_thread):
            self.statusBar().showMessage(strings.APPLY_CANCELLING, 5000)
            return
        box = QMessageBox(self)
        box.setWindowTitle(strings.ROLLBACK_LAST_CONFIRM_TITLE)
        box.setText(
            strings.ROLLBACK_LAST_CONFIRM.format(title=entry.title, category=entry.category)
        )
        box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return
        self._removing_card = None
        self._rollback_title = entry.title
        thread = QThread()
        worker = RollbackWorker(entry.category, entry.title, entry.snapshot_id)
        self._rollback_thread = thread
        self._rollback_worker = worker
        TaskGuard(thread, worker)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.done.connect(self._on_remove_done)
        worker.error.connect(self._on_remove_error)
        worker.done.connect(thread.quit)
        worker.error.connect(thread.quit)
        thread.finished.connect(self._on_rollback_thread_finished)
        thread.start()
        self.statusBar().showMessage(strings.APPLY_STEP_BROADCAST, 5000)

    def _open_file_install(self) -> None:
        """Установка из локального файла/папки: выбор файла → категория → диалог."""
        if not kernel.KERNEL_AVAILABLE:
            self.statusBar().showMessage(strings.HEADER_KERNEL_DOWN, 10000)
            return
        path, _ = QFileDialog.getOpenFileName(
            self, strings.FILE_INSTALL_TITLE, "", strings.FILE_INSTALL_FILTER
        )
        if not path:
            return
        file_path = Path(path)
        if not file_path.exists():
            self.statusBar().showMessage(
                strings.FILE_INSTALL_MISSING.format(path=path), 10000
            )
            return
        categories = [c for c in CATEGORIES if c in PACKAGE_BUILDERS]
        labels = [strings.TAB_NAMES.get(c, c) for c in categories]
        current = self._tabs.currentIndex()
        guess = categories[min(current, len(categories) - 1)] if categories else "themes"
        guess_index = categories.index(guess) if guess in categories else 0
        category, ok = QInputDialog.getItem(
            self,
            strings.FILE_INSTALL_TITLE,
            strings.FILE_INSTALL_TITLE,
            labels,
            guess_index,
            False,
        )
        if not ok or category not in labels:
            return
        cat = categories[labels.index(category)]
        item = CatalogItem(
            title=file_path.name,
            category=cat,
            source_url="",
            download_url="",
            source=strings.FILE_INSTALL_TITLE,
        )
        dlg = ApplyDialog(
            item,
            self,
            resolver_factory=lambda: resolve_local(file_path, cat, title=file_path.name),
        )
        dlg.exec()
        dlg.deleteLater()
        self._refresh_grid_states()
        self._refresh_statusbar()

    def _open_apply(self, card: CardWidget) -> None:
        if not kernel.KERNEL_AVAILABLE:
            self.statusBar().showMessage(strings.HEADER_KERNEL_DOWN, 10000)
            return
        dlg = ApplyDialog(card.item, self)
        dlg.exec()
        dlg.deleteLater()  # иначе каждый диалог навсегда остаётся ребёнком главного окна
        self._refresh_grid_states()
        self._refresh_statusbar()

    def _refresh_grid_states(self) -> None:
        """Обновить бейджи «установлено»/кнопки «Снять» во всех сетках без перезагрузки."""
        for grid in self._grids.values():
            grid.refresh_states()

    def _remove_item(self, card: CardWidget) -> None:
        """Одноклик «Снять» с карточки: подтверждение → откат снапшота в потоке."""
        if not kernel.KERNEL_AVAILABLE:
            self.statusBar().showMessage(strings.HEADER_KERNEL_DOWN, 10000)
            return
        state = card.installed_entry()
        if state is None:  # журнал разошёлся с карточкой — просто перерисуем её
            card.refresh_state()
            return
        if is_running(self._rollback_thread):
            self.statusBar().showMessage(strings.APPLY_CANCELLING, 5000)
            return
        box = QMessageBox(self)
        box.setWindowTitle(strings.CARD_REMOVE_CONFIRM_TITLE)
        box.setText(strings.CARD_REMOVE_CONFIRM.format(title=card.item.title))
        box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return
        card.set_removing(True)
        self._removing_card = card
        thread = QThread()
        worker = RollbackWorker(card.item.category, card.item.title, state.snapshot_id)
        self._rollback_thread = thread
        self._rollback_worker = worker
        TaskGuard(thread, worker)  # переживает окно до реального выхода потока
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.done.connect(self._on_remove_done)
        worker.error.connect(self._on_remove_error)
        worker.done.connect(thread.quit)
        worker.error.connect(thread.quit)
        thread.finished.connect(self._on_rollback_thread_finished)
        thread.start()
        self.statusBar().showMessage(strings.APPLY_STEP_BROADCAST, 5000)

    def _on_rollback_thread_finished(self) -> None:
        self._rollback_thread = None
        self._rollback_worker = None

    def _on_remove_done(self, report: dict[str, Any]) -> None:
        card = self._removing_card
        self._removing_card = None
        title = card.item.title if card is not None else str(getattr(self, "_rollback_title", ""))
        self._rollback_title = ""
        if card is not None:
            card.set_removing(False)
        failures = report.get("failures", [])
        self._refresh_grid_states()
        self._refresh_statusbar()
        if failures:
            message = strings.kernel_message(str(failures))
            template = strings.CARD_REMOVE_FAILED if card is not None else strings.ROLLBACK_LAST_FAILED
            self.statusBar().showMessage(template.format(message=message), 15000)
        else:
            template = strings.CARD_REMOVED if card is not None else strings.ROLLBACK_LAST_DONE
            self.statusBar().showMessage(template.format(title=title), 10000)

    def _on_remove_error(self, message: str) -> None:
        log.error("remove (rollback): %s", message)
        card = self._removing_card
        self._removing_card = None
        self._rollback_title = ""
        if card is not None:
            card.set_removing(False)
            self.statusBar().showMessage(
                strings.CARD_REMOVE_FAILED.format(message=strings.kernel_message(message)), 15000
            )
        else:
            self.statusBar().showMessage(
                strings.ROLLBACK_LAST_FAILED.format(message=strings.kernel_message(message)), 15000
            )
        self._refresh_grid_states()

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
        thread = QThread()
        self._update_thread = thread
        worker = CheckWorker(strings.APP_REPO, self._cfg.github_token)
        self._update_worker = worker
        TaskGuard(thread, worker)
        worker.moveToThread(thread)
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
        for thread in (
            self._thread,
            getattr(self, "_update_thread", None),
            getattr(self, "_rollback_thread", None),
            getattr(getattr(self, "_presets_tab", None), "_thread", None),
            getattr(getattr(self, "_snapshots_tab", None), "_thread", None),
        ):
            wait_thread(thread)
        # Потоки без родителя-виджета: если кто-то ещё жив, дождёмся его здесь,
        # иначе Qt разрушит QThread под работающим run() при выходе процесса.
        wait_all(5000)
        self._db.close()
        super().closeEvent(event)
