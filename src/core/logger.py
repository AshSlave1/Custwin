"""Логгер: rotating-файлы в %LOCALAPPDATA%\\Veneer\\logs (5 x 1 МБ) + консоль."""
from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler

from core import config

_FMT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
_configured = False

#: Секреты в тексте логов (httpx пишет полный URL с query-параметрами на INFO).
#: Маскируем значения `access_token=…`, `token=…`, `password=…` и т.п.
_SECRET_QUERY = re.compile(
    r"(?i)\b(access_token|token|api[_-]?key|password|passwd|secret)(=|%3D)[^&\s\"']+"
)


def mask_secrets_text(text: str) -> str:
    """Спрятать значения секретных query-параметров в строке лога/отчёта."""
    return _SECRET_QUERY.sub(r"\1\2***", text or "")


class _SecretMaskFilter(logging.Filter):
    """Фильтр логгера: не даёт токенам из URL попасть в файл и диагностику."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        masked = mask_secrets_text(message)
        if masked != message:
            record.msg = masked
            record.args = ()
        return True


def setup(level: int = logging.INFO) -> None:
    """Настроить корневой логгер приложения (один раз на процесс)."""
    global _configured
    if _configured:
        return
    config.ensure_dirs()
    root = logging.getLogger()
    root.setLevel(level)

    fh = RotatingFileHandler(
        config.LOGS_DIR / "veneer.log",
        maxBytes=1_000_000,
        backupCount=5,
        encoding="utf-8",
    )
    fh.setFormatter(logging.Formatter(_FMT))
    fh.addFilter(_SecretMaskFilter())
    root.addHandler(fh)

    sh = logging.StreamHandler()
    sh.setFormatter(logging.Formatter(_FMT))
    sh.addFilter(_SecretMaskFilter())
    root.addHandler(sh)
    _configured = True


def get(name: str) -> logging.Logger:
    """Логгер модуля (setup() вызывается в main до первого использования)."""
    return logging.getLogger(name)
