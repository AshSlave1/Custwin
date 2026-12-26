"""Точка входа Veneer: логгер → конфиг → проверка ядра → окно.

Запуск: `python src/main.py` (или собранный PyInstaller-дистрибутив).
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QLocale
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from assets import strings
from core import config, kernel, logger
from core.config import Config
from core.migration import migrate_legacy


def main() -> int:
    """Запуск приложения; возвращает код выхода."""
    logger.setup()
    log = logger.get("main")
    mig = migrate_legacy()
    if mig.migrated:
        log.info(
            "Перенос данных CustMgr → Veneer: файлов %d, пропущено %d, путей переписано %d, ошибок %d",
            mig.moved_files, mig.skipped, mig.rewritten, len(mig.errors),
        )
        for err in mig.errors:
            log.warning("миграция: %s", err)
    cfg: Config = config.load()
    config.ensure_dirs()
    strings.set_language(config.resolve_language(cfg.language, QLocale.system().name()))

    app = QApplication(sys.argv)
    app.setApplicationName("Veneer")
    app.setOrganizationName("Veneer")
    icon_path = Path(__file__).resolve().parent / "assets" / "icons" / "app.ico"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    # Статус ядра — честно в лог; UI покажет бейдж.
    if kernel.KERNEL_AVAILABLE:
        try:
            log.info("Ядро: %s", kernel.ping())
            info = kernel.get_system_info()
            log.info(
                "Система: build=%s ubr=%s ver=%s dpi=%s%% win11=%s",
                info.build, info.ubr, info.display_version, info.dpi_percent, info.is_windows_11,
            )
            if info.is_windows_11:
                log.warning("Обнаружена Windows 11 — применение кастомизации будет отклонено (честно).")
        except Exception as e:  # ядро есть, но вызов упал — работаем в режиме каталога
            log.warning("Ядро импортировано, но ping упал: %s", e)
    else:
        log.warning("Ядро недоступно: только каталог, без применения (см. README «Сборка за 5 команд»).")

    # Импорт окна — после QApplication (PySide6 требует инстанс до виджетов).
    from ui.main_window import MainWindow

    window = MainWindow(cfg)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
