"""Экран «О программе»: имя, версия, лицензии проекта и хука темы.

Тексты лицензий не дублируются в окне — только названия и ссылки на файлы в
репозитории (в дистрибутиве они лежат в `_internal\\licenses\\`). Так при
изменении лицензии не придётся синхронизировать три копии текста.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from assets import strings

REPO_URL = "https://github.com/AshSlave1/Veneer"
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"


def about_links() -> list[tuple[str, str]]:
    """Подписи и адреса ссылок на странице «О программе»."""
    return [
        (strings.ABOUT_OPEN_REPO, REPO_URL),
        (strings.ABOUT_OPEN_LICENSE_MIT, f"{REPO_URL}/blob/main/LICENSE"),
        (strings.ABOUT_OPEN_LICENSE_LGPL, f"{REPO_URL}/blob/main/native/COPYING.LGPL-2.1"),
        (strings.ABOUT_OPEN_NATIVE, f"{REPO_URL}/tree/main/native"),
    ]


def _license_items() -> list[str]:
    return [
        strings.ABOUT_LICENSE_MIT,
        strings.ABOUT_LICENSE_HOOK,
        strings.ABOUT_LICENSE_PHNT,
    ]


class AboutDialog(QDialog):
    """Модальный экран «О программе»."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(strings.ABOUT_TITLE)
        self.setModal(True)
        self.setMinimumWidth(520)
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(12)
        logo_path = ASSETS_DIR / "icons" / "app.ico"
        if logo_path.exists():
            logo = QLabel()
            logo.setObjectName("logo")
            logo.setFixedSize(48, 48)
            logo.setPixmap(QIcon(str(logo_path)).pixmap(QSize(48, 48)))
            top.addWidget(logo)

        name_col = QVBoxLayout()
        name_col.setContentsMargins(0, 0, 0, 0)
        name_col.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(8)
        name = QLabel(strings.APP_NAME)
        name.setObjectName("aboutName")
        name_row.addWidget(name)
        version = QLabel(f"v{strings.APP_VERSION}")
        version.setObjectName("aboutVersion")
        name_row.addWidget(version)
        name_row.addStretch(1)
        name_col.addLayout(name_row)
        tagline = QLabel(strings.ABOUT_TAGLINE)
        tagline.setObjectName("appSubtitle")
        name_col.addWidget(tagline)
        top.addLayout(name_col, 1)
        lay.addLayout(top)

        card = QFrame()
        card.setObjectName("aboutCard")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(16, 14, 16, 14)
        card_lay.setSpacing(8)
        heading = QLabel(strings.ABOUT_LICENSES_HEADING)
        heading.setObjectName("licenseHeading")
        card_lay.addWidget(heading)
        for line in _license_items():
            item = QLabel(f"•  {line}")
            item.setObjectName("licenseItem")
            card_lay.addWidget(item)
        note = QLabel(strings.ABOUT_LICENSES_NOTE)
        note.setObjectName("sectionHint")
        card_lay.addWidget(note)
        lay.addWidget(card)

        links_row = QHBoxLayout()
        links_row.setSpacing(8)
        for label, url in about_links():
            btn = QPushButton(label)
            btn.setObjectName("linkButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(url)
            btn.clicked.connect(lambda _checked=False, u=url: self._open(u))
            links_row.addWidget(btn)
        links_row.addStretch(1)
        lay.addLayout(links_row)

        bottom = QHBoxLayout()
        self._diag_btn = QPushButton(strings.DIAG_EXPORT_BUTTON)
        self._diag_btn.setObjectName("ghostButton")
        self._diag_btn.clicked.connect(self._export_diagnostics)
        bottom.addWidget(self._diag_btn)
        bottom.addStretch(1)
        close = QPushButton(strings.ABOUT_CLOSE)
        close.setObjectName("primaryButton")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        lay.addLayout(bottom)

    def _export_diagnostics(self) -> None:
        """Сохранить отчёт диагностики (без токенов) в загрузки и сказать путь."""
        from core import diagnostics

        try:
            path = diagnostics.export_diagnostics(diagnostics.default_export_path())
        except Exception as e:
            QMessageBox.warning(
                self,
                strings.DIAG_ERROR_TITLE,
                strings.DIAG_EXPORT_FAILED.format(message=str(e)),
            )
            return
        QMessageBox.information(
            self,
            strings.DIAG_EXPORT_TITLE,
            strings.DIAG_EXPORTED.format(path=path),
        )

    def _open(self, url: str) -> None:
        QDesktopServices.openUrl(QUrl(url))
