"""Точка входа Veneer: логгер → конфиг → проверка ядра → окно.

Запуск: `python src/main.py` (или собранный PyInstaller-дистрибутив).
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QLocale
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from assets import strings
from core import config, kernel, logger
from core.config import Config
from core.migration import migrate_legacy


def _install_error_hook(log: Any) -> None:
    """Автоотчёт при необработанной ошибке: диагностика в загрузки + строка в лог."""
    import sys as _sys

    def hook(exc_type: Any, exc: Any, tb: Any) -> None:
        log.exception("необработанная ошибка", exc_info=(exc_type, exc, tb))
        try:
            from core import diagnostics

            path = diagnostics.export_diagnostics(
                diagnostics.default_export_path(),
                error=f"{exc_type.__name__}: {exc}",
            )
            log.info("автоотчёт диагностики: %s", path)
        except Exception as e:  # отчёт об ошибке не должен ронять обработчик
            log.warning("автоотчёт не сохранён: %s", e)

    _sys.excepthook = hook


def main() -> int:
    """Запуск приложения; возвращает код выхода."""
    logger.setup()
    log = logger.get("main")
    _install_error_hook(log)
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
    from ui.threads import wait_all

    window = MainWindow(cfg)
    window.show()
    rc = app.exec()
    # Фоновые потоки без родителя-виджета должны завершиться до разрушения
    # QApplication, иначе Qt падает с «QThread: Destroyed while thread is running».
    if not wait_all(15000):
        log.warning("фоновые потоки не завершились за 15 с — выход принудительный")
    return rc


if __name__ == "__main__":
    sys.exit(main())
