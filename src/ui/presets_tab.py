"""Вкладка «Пресеты»: список пресетов, состав, создание из текущего
состояния, импорт/экспорт файлом, удаление и применение разом.

Применение идёт через `presets.apply_preset` в QThread-воркере: главный
поток UI не блокируется на скачивании/операциях системы.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import presets
from assets import strings
from catalog.db import CatalogDb
from catalog.models import CATEGORIES, CatalogItem
from ui.threads import TaskGuard, is_running


class PresetApplyWorker(QObject):
    """Применение пресета в отдельном потоке."""

    done = Signal(object)
    failed = Signal(str)
    progress = Signal(str, int)

    def __init__(self, preset: presets.Preset) -> None:
        super().__init__()
        self._preset = preset

    def run(self) -> None:
        try:
            result = presets.apply_preset(
                self._preset,
                progress=lambda name, i, total: self.progress.emit(
                    name, int(i / max(total, 1) * 100)
                ),
            )
            self.done.emit(result)
        except Exception as e:
            self.failed.emit(strings.kernel_message(str(e)))


class PresetCatalogDialog(QDialog):
    """Диалог выбора карточек из каталога для добавления в пресет."""

    def __init__(self, parent: QWidget | None = None, db: CatalogDb | None = None) -> None:
        super().__init__(parent)
        self._db = db
        self._rows: list[CatalogItem] = []
        self.setWindowTitle(strings.PRESETS_CATALOG_TITLE)
        self.resize(560, 420)
        lay = QVBoxLayout(self)

        bar = QHBoxLayout()
        self._search = QLineEdit()
        self._search.setPlaceholderText(strings.PRESETS_CATALOG_SEARCH)
        self._search.textChanged.connect(self.reload)
        bar.addWidget(self._search, 1)
        self._category = QComboBox()
        self._category.addItem(strings.PRESETS_CATALOG_ALL, "")
        for cat in CATEGORIES:
            self._category.addItem(strings.TAB_NAMES.get(cat, cat), cat)
        self._category.currentIndexChanged.connect(self.reload)
        bar.addWidget(self._category)
        lay.addLayout(bar)

        self._list = QListWidget()
        self._list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        lay.addWidget(self._list, 1)

        self._empty = QLabel("")
        self._empty.setObjectName("statusNote")
        lay.addWidget(self._empty)

        buttons = QDialogButtonBox()
        add_btn = buttons.addButton(strings.PRESETS_ADD, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(strings.PRESETS_CANCEL, QDialogButtonBox.ButtonRole.RejectRole)
        add_btn.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.reload()

    def reload(self) -> None:
        self._list.clear()
        self._rows = []
        if self._db is None:
            self._db = CatalogDb()
        query = self._search.text().strip()
        category = self._category.currentData() or None
        items = self._db.query(category=category, search=query, limit=200)
        for item in items:
            self._rows.append(item)
            label = strings.SNAPSHOTS_SEPARATOR.join(
                (item.title, strings.TAB_NAMES.get(item.category, item.category))
            )
            row = QListWidgetItem(label)
            row.setData(Qt.ItemDataRole.UserRole, len(self._rows) - 1)
            self._list.addItem(row)
        self._empty.setText("" if items else strings.PRESETS_CATALOG_EMPTY)

    def selected_items(self) -> list[CatalogItem]:
        out: list[CatalogItem] = []
        for row in self._list.selectedItems():
            index = row.data(Qt.ItemDataRole.UserRole)
            if isinstance(index, int) and 0 <= index < len(self._rows):
                out.append(self._rows[index])
        return out


class PresetsTab(QWidget):
    """Список пресетов, их состав и действия."""

    #: Сигнал после применения пресета — главное окно обновляет карточки.
    applied = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._thread: QThread | None = None
        self._worker: Any = None
        self._presets: dict[str, presets.Preset] = {}
        self._current_id: str = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        title = QLabel(strings.TAB_NAMES["presets"])
        title.setObjectName("tabHeading")
        lay.addWidget(title)

        hint = QLabel(strings.PRESETS_HINT)
        hint.setObjectName("sectionHint")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self._list = QListWidget()
        self._list.setObjectName("presetList")
        self._list.currentItemChanged.connect(self._on_selected)
        lay.addWidget(self._list, 1)

        row = QHBoxLayout()
        self._apply_btn = QPushButton(strings.PRESETS_APPLY)
        self._apply_btn.setObjectName("primaryButton")
        self._apply_btn.clicked.connect(self._apply_selected)
        row.addWidget(self._apply_btn)
        create_btn = QPushButton(strings.PRESETS_CREATE_FROM_STATE)
        create_btn.clicked.connect(self._create_from_state)
        row.addWidget(create_btn)
        import_btn = QPushButton(strings.PRESETS_IMPORT)
        import_btn.clicked.connect(self._import_file)
        row.addWidget(import_btn)
        self._export_btn = QPushButton(strings.PRESETS_EXPORT)
        self._export_btn.clicked.connect(self._export_selected)
        row.addWidget(self._export_btn)
        self._delete_btn = QPushButton(strings.PRESETS_DELETE)
        self._delete_btn.setObjectName("dangerButton")
        self._delete_btn.clicked.connect(self._delete_selected)
        row.addWidget(self._delete_btn)
        refresh_btn = QPushButton(strings.PRESETS_REFRESH)
        refresh_btn.clicked.connect(self.reload)
        row.addWidget(refresh_btn)
        row.addStretch(1)
        lay.addLayout(row)

        items_header = QLabel(strings.PRESETS_ITEMS_HEADER)
        items_header.setObjectName("sectionTitle")
        lay.addWidget(items_header)
        edit_hint = QLabel(strings.PRESETS_EDIT_HINT)
        edit_hint.setObjectName("sectionHint")
        edit_hint.setWordWrap(True)
        lay.addWidget(edit_hint)

        self._items_list = QListWidget()
        self._items_list.setObjectName("presetItems")
        lay.addWidget(self._items_list, 1)

        items_row = QHBoxLayout()
        add_btn = QPushButton(strings.PRESETS_ADD_FROM_CATALOG)
        add_btn.clicked.connect(self._add_from_catalog)
        items_row.addWidget(add_btn)
        self._remove_btn = QPushButton(strings.PRESETS_REMOVE_ITEM)
        self._remove_btn.clicked.connect(self._remove_item)
        items_row.addWidget(self._remove_btn)
        items_row.addStretch(1)
        lay.addLayout(items_row)

        self._status = QLabel("")
        self._status.setObjectName("statusNote")
        self._status.setWordWrap(True)
        lay.addWidget(self._status)
        self.reload()

    def _set_status(self, text: str) -> None:
        self._status.setText(text)

    def reload(self) -> None:
        """Перечитать пресеты из файла хранилища."""
        presets_list = presets.load_presets()
        self._presets = {p.id: p for p in presets_list}
        self._list.blockSignals(True)
        self._list.clear()
        if not presets_list:
            self._list.addItem(strings.PRESETS_EMPTY)
        for preset in presets_list:
            label = strings.SNAPSHOTS_SEPARATOR.join(
                (preset.name, f"{strings.SNAPSHOTS_ENTRIES}: {len(preset.items)}")
            )
            row = QListWidgetItem(label)
            row.setData(Qt.ItemDataRole.UserRole, preset.id)
            self._list.addItem(row)
        self._list.blockSignals(False)
        if presets_list:
            self._list.setCurrentRow(0)
            self._on_selected(self._list.currentItem(), None)
        else:
            self._current_id = ""
            self._items_list.clear()
        self._apply_btn.setEnabled(bool(presets_list))
        self._export_btn.setEnabled(bool(presets_list))
        self._delete_btn.setEnabled(bool(presets_list))

    def _on_selected(self, current: Any, _previous: Any) -> None:
        if current is None:
            self._current_id = ""
            self._items_list.clear()
            return
        preset_id = current.data(Qt.ItemDataRole.UserRole)
        preset = self._presets.get(str(preset_id))
        self._current_id = str(preset_id) if preset else ""
        self._items_list.clear()
        if preset is None:
            return
        for item in preset.items:
            label = strings.SNAPSHOTS_SEPARATOR.join(
                (item.title, strings.TAB_NAMES.get(item.category, item.category))
            )
            row = QListWidgetItem(label)
            row.setData(Qt.ItemDataRole.UserRole, f"{item.category}\x1f{item.title}")
            self._items_list.addItem(row)

    def _current_preset(self) -> presets.Preset | None:
        return self._presets.get(self._current_id)

    def _create_from_state(self) -> None:
        name, ok = QInputDialog.getText(
            self, strings.PRESETS_NAME_TITLE, strings.PRESETS_NAME_PROMPT
        )
        if not ok:
            return
        name = name.strip()
        if not name:
            self._set_status(strings.PRESETS_NAME_EMPTY)
            return
        preset, missing = presets.preset_from_state(CatalogDb(), name)
        if not preset.items and not missing:
            self._set_status(strings.PRESETS_NOTHING_INSTALLED)
            return
        presets.upsert_preset(preset)
        self.reload()
        if missing:
            self._set_status(
                strings.PRESETS_CREATED_MISSING.format(name=preset.name, missing=", ".join(missing))
            )
        else:
            self._set_status(
                strings.PRESETS_CREATED.format(name=preset.name, count=len(preset.items))
            )

    def _import_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, strings.PRESETS_IMPORT, "", "JSON (*.json)"
        )
        if not path:
            return
        self.import_path(Path(path))

    def import_path(self, path: Path) -> None:
        try:
            preset = presets.import_preset(path)
        except ValueError as e:
            self._set_status(str(e))
            return
        presets.upsert_preset(preset)
        self.reload()
        self._set_status(strings.PRESETS_IMPORTED.format(name=preset.name))

    def _export_selected(self) -> None:
        preset = self._current_preset()
        if preset is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, strings.PRESETS_EXPORT, f"{preset.name}.json", "JSON (*.json)"
        )
        if not path:
            return
        self.export_path(preset, Path(path))

    def export_path(self, preset: presets.Preset, path: Path) -> None:
        try:
            presets.export_preset(preset, path)
        except OSError as e:
            self._set_status(strings.PRESETS_EXPORT_FAILED.format(message=str(e)))
            return
        self._set_status(strings.PRESETS_EXPORTED.format(path=str(path)))

    def _delete_selected(self) -> None:
        preset = self._current_preset()
        if preset is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle(strings.PRESETS_DELETE_CONFIRM_TITLE)
        box.setText(strings.PRESETS_DELETE_CONFIRM.format(name=preset.name))
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        presets.delete_preset(preset.id)
        self.reload()
        self._set_status(strings.PRESETS_DELETED.format(name=preset.name))

    def _add_from_catalog(self) -> None:
        preset = self._current_preset()
        if preset is None:
            return
        dialog = PresetCatalogDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.add_items(preset, dialog.selected_items())

    def add_items(self, preset: presets.Preset, items: list[CatalogItem]) -> int:
        existing = {(i.category, i.title) for i in preset.items}
        added = 0
        for item in items:
            key = (item.category, item.title)
            if key in existing:
                continue
            existing.add(key)
            preset.items.append(item)
            added += 1
        if added:
            presets.upsert_preset(preset)
            self.reload()
            self._select_id(preset.id)
            self._set_status(strings.PRESETS_ADDED.format(count=added))
        else:
            self._set_status(strings.PRESETS_DUPLICATE)
        return added

    def _select_id(self, preset_id: str) -> None:
        for row_index in range(self._list.count()):
            row = self._list.item(row_index)
            if row.data(Qt.ItemDataRole.UserRole) == preset_id:
                self._list.setCurrentRow(row_index)
                return

    def _remove_item(self) -> None:
        preset = self._current_preset()
        row = self._items_list.currentItem()
        if preset is None or row is None:
            return
        key = str(row.data(Qt.ItemDataRole.UserRole))
        category, _, title = key.partition("\x1f")
        preset.items = [i for i in preset.items if not (i.category == category and i.title == title)]
        presets.upsert_preset(preset)
        self.reload()
        self._select_id(preset.id)
        self._set_status(strings.PRESETS_REMOVED)

    def _apply_selected(self) -> None:
        preset = self._current_preset()
        if preset is None:
            return
        if not preset.items:
            self._set_status(strings.PRESETS_EMPTY_APPLY)
            return
        box = QMessageBox(self)
        box.setWindowTitle(strings.PRESETS_APPLY_CONFIRM_TITLE)
        box.setText(
            strings.PRESETS_APPLY_CONFIRM.format(name=preset.name, count=len(preset.items))
            + f"\n\n{strings.PRESETS_APPLY_NOTE}"
        )
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        self.start_apply(preset)

    def start_apply(self, preset: presets.Preset) -> None:
        if is_running(self._thread):
            self._set_status(strings.PRESETS_APPLY_NOTE)
            return
        self._apply_btn.setEnabled(False)
        self._set_status(strings.PRESETS_APPLYING.format(name=preset.name))
        worker = PresetApplyWorker(preset)
        self._worker = worker
        thread = QThread()
        self._thread = thread
        TaskGuard(thread, worker)  # поток переживает закрытие окна
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(lambda name, _pct: self._set_status(name))
        worker.done.connect(self._on_applied)
        worker.failed.connect(self._on_apply_failed)
        worker.done.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(self._on_worker_finished)
        thread.start()

    def _on_worker_finished(self) -> None:
        self._thread = None
        self._worker = None
        self._apply_btn.setEnabled(bool(self._presets))

    def _on_applied(self, result: Any) -> None:
        count = len(getattr(result, "applied", []))
        self.applied.emit()
        text = strings.PRESETS_APPLIED.format(count=count)
        warnings = list(getattr(result, "warnings", []))
        if warnings:
            text += f" {strings.SNAPSHOTS_ERRORS}: " + "; ".join(warnings)
        self._set_status(text)

    def _on_apply_failed(self, message: str) -> None:
        self._set_status(message)
