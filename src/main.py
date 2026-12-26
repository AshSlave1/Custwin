"""Точка входа CustMgr: логгер → конфиг → проверка ядра → окно.

Запуск: `python src/main.py` (или собранный PyInstaller-дистрибутив).
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from core import config, kernel, logger
from core.config import Config


def main() -> int:
    """Запуск приложения; возвращает код выхода."""
    logger.setup()
    log = logger.get("main")
    cfg: Config = config.load()
    config.ensure_dirs()

    app = QApplication(sys.argv)
    app.setApplicationName("CustMgr")
    app.setOrganizationName("CustMgr")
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
