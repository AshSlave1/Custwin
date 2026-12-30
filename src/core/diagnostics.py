"""Экспорт диагностики: версия ОС, версия Veneer, конфиг без токенов,
состояние источников, последние записи журнала и хвост лога.

Модуль только собирает данные (никаких системных записей), поэтому же
используется в автоотчёте при ошибке. Секреты (токены/пароли) вырезаются
до сериализации — проверяется тестом.
"""
from __future__ import annotations

import json
import platform
import re
import sys
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from assets import strings
from core import config, journal, kernel, logger
from core.logger import get

log = get(__name__)

#: Ключи, значение которых нельзя показывать в экспорте (маскируются).
_SECRET_KEY = re.compile(r"(token|secret|password|passwd|api[_-]?key)", re.IGNORECASE)
#: Сколько последних записей журнала и строк лога попадает в отчёт.
JOURNAL_TAIL = 30
LOG_TAIL_LINES = 80


def mask_secrets(data: Any) -> Any:
    """Рекурсивно заменить значения секретных ключей на «***» (пустые — «»)."""
    if isinstance(data, dict):
        out: dict[str, Any] = {}
        for key, value in data.items():
            if isinstance(key, str) and _SECRET_KEY.search(key):
                out[key] = "***" if value else ""
            else:
                out[key] = mask_secrets(value)
        return out
    if isinstance(data, list):
        return [mask_secrets(v) for v in data]
    return data


def _config_dict(cfg: Any) -> dict[str, Any]:
    if is_dataclass(cfg) and not isinstance(cfg, type):
        raw = asdict(cfg)
    elif isinstance(cfg, dict):
        raw = dict(cfg)
    else:
        raw = {}
    masked = mask_secrets(raw)
    return masked if isinstance(masked, dict) else {}


def _system_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "kernel_available": bool(kernel.KERNEL_AVAILABLE),
    }
    try:
        sysinfo = kernel.get_system_info()
        info["windows"] = {
            "build": sysinfo.build,
            "ubr": sysinfo.ubr,
            "display_version": sysinfo.display_version,
            "is_64bit": sysinfo.is_64bit,
            "dpi_percent": sysinfo.dpi_percent,
            "is_windows_11": sysinfo.is_windows_11,
            "apps_use_light_theme": sysinfo.apps_use_light_theme,
            "system_uses_light_theme": sysinfo.system_uses_light_theme,
        }
    except Exception as e:  # честная деградация без ядра/в Ref-режиме
        info["windows"] = {"error": strings.kernel_message(str(e))}
    return info


def _sources_state(db: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"configured": {}, "checked": {}}
    try:
        cfg = config.load()
        sources = cfg.sources
        if is_dataclass(sources):
            out["configured"] = mask_secrets(asdict(sources))
    except Exception as e:
        out["configured"] = {"error": strings.kernel_message(str(e))}
    if db is not None:
        try:
            out["checked"] = mask_secrets(db.source_statuses())
        except Exception as e:
            out["checked"] = {"error": strings.kernel_message(str(e))}
    return out


def _journal_tail(limit: int = JOURNAL_TAIL) -> list[dict[str, Any]]:
    try:
        entries = journal.read_last(limit)
    except Exception as e:
        return [{"error": strings.kernel_message(str(e))}]
    return [
        {
            "ts": e.ts,
            "action": e.action,
            "category": e.category,
            "title": e.title,
            "snapshot_id": e.snapshot_id,
            "status": e.status,
            "details": e.details,
        }
        for e in entries
    ]


def _log_tail(lines: int = LOG_TAIL_LINES) -> str:
    path = config.LOGS_DIR / "veneer.log"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    tail = text.splitlines()[-lines:]
    return logger.mask_secrets_text("\n".join(tail))


def collect_diagnostics(
    cfg: Any = None,
    db: Any = None,
    *,
    error: str = "",
    include_log: bool = True,
) -> dict[str, Any]:
    """Собрать отчёт диагностики (JSON-совместимый словарь, без секретов)."""
    if cfg is None:
        try:
            cfg = config.load()
        except Exception as e:
            log.warning("diagnostics: конфиг недоступен: %s", e)
            cfg = {}
    report: dict[str, Any] = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "app": {"name": strings.APP_NAME, "version": strings.APP_VERSION},
        "system": _system_info(),
        "config": _config_dict(cfg),
        "sources": _sources_state(db),
        "journal": _journal_tail(),
        "error": error,
    }
    if include_log:
        report["log_tail"] = _log_tail()
    masked = mask_secrets(report)
    return masked if isinstance(masked, dict) else report


def diagnostics_text(report: dict[str, Any]) -> str:
    """Человекочитаемое представление отчёта (для окна/буфера)."""
    return json.dumps(report, ensure_ascii=False, indent=2)


def export_diagnostics(
    path: Path | str,
    cfg: Any = None,
    db: Any = None,
    *,
    error: str = "",
    include_log: bool = True,
) -> Path:
    """Сохранить отчёт диагностики в JSON-файл; вернуть путь."""
    target = Path(path)
    report = collect_diagnostics(cfg, db, error=error, include_log=include_log)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(diagnostics_text(report), encoding="utf-8")
    return target


def default_export_path() -> Path:
    """Имя по умолчанию для экспорта: veneer-diagnostics-YYYYMMDD-HHMMSS.json в загрузках."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return config.DOWNLOADS_DIR / f"veneer-diagnostics-{stamp}.json"
