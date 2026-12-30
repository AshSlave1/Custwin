"""Конфигурация и константы путей Veneer.

Правило 6: токены — ТОЛЬКО из config.json (создаётся в %LOCALAPPDATA%\\Veneer),
никогда не в коде. GitHub-токен опционален: API работает и без него (лимиты ниже).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "Veneer"

#: Корневая рабочая папка приложения (вне её Python в системные файлы не пишет).
BASE_DIR: Path = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / APP_NAME
LOGS_DIR: Path = BASE_DIR / "logs"
SNAPSHOTS_DIR: Path = BASE_DIR / "snapshots"
DOWNLOADS_DIR: Path = BASE_DIR / "downloads"
PREVIEW_CACHE_DIR: Path = BASE_DIR / "preview_cache"
DB_PATH: Path = BASE_DIR / "catalog.sqlite3"
CONFIG_PATH: Path = BASE_DIR / "config.json"

MIN_WINDOWS_BUILD = 18362  # 1903 — минимальная проверенная сборка Windows 10

#: Допустимые значения сортировки/фильтров каталога (общие для config и catalog.db).
CATALOG_SORT_KEYS: tuple[str, ...] = (
    "rating", "name", "added", "source", "applicable", "compat",
)
CATALOG_OS_FILTERS: tuple[str, ...] = ("any", "win10", "win11")
CATALOG_LINK_FILTERS: tuple[str, ...] = ("any", "with", "without")
CATALOG_INSTALLED_FILTERS: tuple[str, ...] = ("any", "yes", "no")


@dataclass
class SourcesConfig:
    """Таймауты/поведение источников (правило 4: без обхода блокировок)."""

    head_timeout_sec: float = 5.0
    head_attempts: int = 2
    deviantart_timeout_sec: float = 5.0  # нестабилен из РФ — короткий таймаут
    crawl_page_limit: int = 3
    forum_sections: list[list[str]] = field(default_factory=list)
    #: Зеркала CDN для публичных ссылок GitHub (правило 4: без обхода блокировок).
    mirrors_enabled: bool = False
    mirrors: list[str] = field(default_factory=list)  # пусто = downloader.mirrors.DEFAULT_MIRRORS

@dataclass
class Config:
    """Пользовательская конфигурация (config.json)."""

    github_token: str = ""  # опционально; пустая строка = без токена
    theme_mode: str = "system"  # "light" | "dark" | "system"
    accent_color: str = ""  # "" = акцент берётся из палитры; иначе hex #RRGGBB
    palette: str = "neon"  # neon | aurora | ember | graphite (ui/palettes.py)
    language: str = "system"  # "system" | "ru" | "en" (assets/strings.py)
    check_updates: bool = True  # тихая проверка обновлений при старте
    telegram_channels: list[str] = field(default_factory=list)  # публичные каналы t.me/s/<имя>
    vk_group: str = ""  # домен сообщества VK (без https://vk.com/)
    vk_token: str = ""  # пользовательский токен VK (опционально, правило 6)
    sources: SourcesConfig = field(default_factory=SourcesConfig)
    #: Вид каталога (сортировка/фильтры), сохраняется между запусками (3.8).
    catalog_sort: str = "rating"
    catalog_os_filter: str = "any"
    catalog_link_filter: str = "any"
    catalog_source_filter: str = ""
    catalog_installed_filter: str = "any"


def ensure_dirs() -> None:
    """Создать рабочие папки (идемпотентно)."""
    for p in (BASE_DIR, LOGS_DIR, SNAPSHOTS_DIR, DOWNLOADS_DIR, PREVIEW_CACHE_DIR):
        p.mkdir(parents=True, exist_ok=True)


def resolve_language(setting: str, system_locale: str) -> str:
    """Язык интерфейса по настройке и системной локали: всегда «ru» или «en».

    setting — значение из config.json («system» | «ru» | «en»); system_locale —
    имя локали Qt (`QLocale.system().name()`, например "ru_RU" или "en_US").
    Русская локаль → русский интерфейс, любая другая → английский: язык
    по умолчанию не должен быть чужим для англоязычной системы.
    """
    if setting in ("ru", "en"):
        return setting
    return "ru" if system_locale.lower().startswith("ru") else "en"


#: Старый дефолт Windows 10 — не считаем выбором пользователя (палитры дают свой).
LEGACY_ACCENT = "#0078D7"
_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def _clean_accent(value: object) -> str:
    """Акцент из конфига: валидный hex или "" (тогда цвет берётся из палитры)."""
    if not isinstance(value, str) or not value.strip():
        return ""
    acc = value.strip()
    if acc.upper() == LEGACY_ACCENT:
        return ""
    return acc if _HEX_RE.match(acc) else ""


def _clean_bool(value: object, default: bool) -> bool:
    """Логическое из JSON: bool, «yes/no/1/0/true/false» или дефолт."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on", "да"):
            return True
        if low in ("0", "false", "no", "off", "нет"):
            return False
    return default


def _clean_float(value: object, default: float, *, minimum: float = 0.0) -> float:
    """Положительное число из JSON (строка «5» тоже поймёт), иначе дефолт."""
    if isinstance(value, bool):
        return default
    num: float | None = None
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, str):
        try:
            num = float(value.strip().replace(",", "."))
        except ValueError:
            return default
    if num is None or num <= minimum:
        return default
    return num


def _clean_int(value: object, default: int, *, minimum: int = 1) -> int:
    """Целое не меньше minimum из JSON, иначе дефолт."""
    if isinstance(value, bool):
        return default
    num: int | None = None
    if isinstance(value, int):
        num = value
    elif isinstance(value, float) and value.is_integer():
        num = int(value)
    elif isinstance(value, str):
        try:
            num = int(value.strip())
        except ValueError:
            return default
    if num is None or num < minimum:
        return default
    return num


def _clean_str_list(value: object) -> list[str]:
    """Список непустых строк; одиночную строку принимаем как список из одной."""
    if isinstance(value, str):
        items: list[object] = [value]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        return []
    out: list[str] = []
    for item in items:
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
    return out


def _clean_sections(value: object) -> list[list[str]]:
    """Пары «URL раздела форума, категория»; мусор пропускается."""
    if not isinstance(value, (list, tuple)):
        return []
    out: list[list[str]] = []
    for entry in value:
        if not isinstance(entry, (list, tuple)) or len(entry) < 2:
            continue
        url = entry[0].strip() if isinstance(entry[0], str) else ""
        category = entry[1].strip() if isinstance(entry[1], str) else ""
        if url and category:
            out.append([url, category])
    return out


def _clean_sources(value: object) -> SourcesConfig:
    """Собрать SourcesConfig из словаря, глотая битые/чужие поля.

    Кривой раздел `sources` не должен ронять весь конфиг: иначе теряются
    токены и настройки пользователя. Непонятные значения заменяются дефолтами
    по одному полю.
    """
    if not isinstance(value, dict):
        return SourcesConfig()
    d = SourcesConfig()
    return SourcesConfig(
        head_timeout_sec=_clean_float(value.get("head_timeout_sec"), d.head_timeout_sec),
        head_attempts=_clean_int(value.get("head_attempts"), d.head_attempts),
        deviantart_timeout_sec=_clean_float(
            value.get("deviantart_timeout_sec"), d.deviantart_timeout_sec
        ),
        crawl_page_limit=_clean_int(value.get("crawl_page_limit"), d.crawl_page_limit),
        forum_sections=_clean_sections(value.get("forum_sections")),
        mirrors_enabled=_clean_bool(value.get("mirrors_enabled"), d.mirrors_enabled),
        mirrors=_clean_str_list(value.get("mirrors")),
    )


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
        sources = _clean_sources(raw.pop("sources", None))
        known = {k: v for k, v in raw.items() if k in Config.__dataclass_fields__}
        cfg = Config(sources=sources, **known)
        if cfg.theme_mode not in ("light", "dark", "system"):
            cfg.theme_mode = "system"
        if cfg.palette not in ("neon", "aurora", "ember", "graphite"):
            cfg.palette = "neon"
        if cfg.language not in ("system", "ru", "en"):
            cfg.language = "system"
        for name in ("github_token", "vk_group", "vk_token"):
            if not isinstance(getattr(cfg, name), str):
                setattr(cfg, name, "")
        cfg.telegram_channels = _clean_str_list(cfg.telegram_channels)
        cfg.check_updates = _clean_bool(cfg.check_updates, True)
        cfg.accent_color = _clean_accent(cfg.accent_color)
        if cfg.catalog_sort not in CATALOG_SORT_KEYS:
            cfg.catalog_sort = "rating"
        if cfg.catalog_os_filter not in CATALOG_OS_FILTERS:
            cfg.catalog_os_filter = "any"
        if cfg.catalog_link_filter not in CATALOG_LINK_FILTERS:
            cfg.catalog_link_filter = "any"
        if cfg.catalog_installed_filter not in CATALOG_INSTALLED_FILTERS:
            cfg.catalog_installed_filter = "any"
        if not isinstance(cfg.catalog_source_filter, str):
            cfg.catalog_source_filter = ""
        return cfg
    except (ValueError, TypeError, OSError) as e:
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
