"""Конфигурация и константы путей CustMgr.

Правило 6: токены — ТОЛЬКО из config.json (создаётся в %LOCALAPPDATA%\\CustMgr),
никогда не в коде. GitHub-токен опционален: API работает и без него (лимиты ниже).
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "CustMgr"

#: Корневая рабочая папка приложения (вне её Python в системные файлы не пишет).
BASE_DIR: Path = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / APP_NAME
LOGS_DIR: Path = BASE_DIR / "logs"
SNAPSHOTS_DIR: Path = BASE_DIR / "snapshots"
DOWNLOADS_DIR: Path = BASE_DIR / "downloads"
DB_PATH: Path = BASE_DIR / "catalog.sqlite3"
CONFIG_PATH: Path = BASE_DIR / "config.json"

MIN_WINDOWS_BUILD = 18362  # 1903 — минимальная проверенная сборка Windows 10


@dataclass
class SourcesConfig:
    """Таймауты/поведение источников (правило 4: без обхода блокировок)."""

    head_timeout_sec: float = 5.0
    head_attempts: int = 2
    deviantart_timeout_sec: float = 5.0  # нестабилен из РФ — короткий таймаут
    crawl_page_limit: int = 3
    forum_sections: list[list[str]] = field(default_factory=list)

@dataclass
class Config:
    """Пользовательская конфигурация (config.json)."""

    github_token: str = ""  # опционально; пустая строка = без токена
    theme_mode: str = "system"  # "light" | "dark" | "system"
    accent_color: str = "#0078D7"  # стартовый акцент = дефолт Windows 10
    experimental_icons: bool = False  # правило 5: выключено по умолчанию
    sources: SourcesConfig = field(default_factory=SourcesConfig)


def ensure_dirs() -> None:
    """Создать рабочие папки (идемпотентно)."""
    for p in (BASE_DIR, LOGS_DIR, SNAPSHOTS_DIR, DOWNLOADS_DIR):
        p.mkdir(parents=True, exist_ok=True)


def load() -> Config:
    """Загрузить конфиг; при отсутствии/повреждении — дефолтный (с предупреждением в лог).

    Повреждённый файл откладывается в config.json.bad — чтобы не потерять
    настройки (например, GitHub-токен) и было видно, что случилось.
    """
    ensure_dirs()
    if not CONFIG_PATH.exists():
        cfg = Config()
        save(cfg)
        return cfg
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise TypeError("корень config.json — не объект")
        sources = SourcesConfig(**raw.pop("sources", {}))
        known = {k: v for k, v in raw.items() if k in Config.__dataclass_fields__}
        cfg = Config(sources=sources, **known)
        if cfg.theme_mode not in ("light", "dark", "system"):
            cfg.theme_mode = "system"
        return cfg
    except (json.JSONDecodeError, TypeError, OSError) as e:
        # Повреждённый конфиг не должен ронять приложение.
        _log_corrupt(e)
        return Config()


def _log_corrupt(err: Exception) -> None:
    """Записать в лог, что config.json не разобран, и отложить его копию."""
    import logging

    log = logging.getLogger(__name__)
    backup = CONFIG_PATH.with_suffix(".json.bad")
    try:
        CONFIG_PATH.replace(backup)
        log.warning(
            "config.json повреждён (%s) — взяты настройки по умолчанию, старый файл: %s",
            err,
            backup,
        )
    except OSError as e:
        log.warning("config.json повреждён (%s); отложить копию не удалось: %s", err, e)


def save(cfg: Config) -> None:
    """Сохранить конфиг (атомарно: запись во временный файл + rename)."""
    ensure_dirs()
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CONFIG_PATH)
