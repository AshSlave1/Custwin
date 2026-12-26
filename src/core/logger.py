"""Логгер: rotating-файлы в %LOCALAPPDATA%\\CustMgr\\logs (5 x 1 МБ) + консоль."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from core import config

_FMT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
_configured = False


def setup(level: int = logging.INFO) -> None:
    """Настроить корневой логгер приложения (один раз на процесс)."""
    global _configured
    if _configured:
        return
    config.ensure_dirs()
    root = logging.getLogger()
    root.setLevel(level)

    fh = RotatingFileHandler(
        config.LOGS_DIR / "custmgr.log",
        maxBytes=1_000_000,
        backupCount=5,
        encoding="utf-8",
    )
    fh.setFormatter(logging.Formatter(_FMT))
    root.addHandler(fh)

    sh = logging.StreamHandler()
    sh.setFormatter(logging.Formatter(_FMT))
    root.addHandler(sh)
    _configured = True


def get(name: str) -> logging.Logger:
    """Логгер модуля (setup() вызывается в main до первого использования)."""
    return logging.getLogger(name)
