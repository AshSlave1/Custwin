"""Строковые ресурсы интерфейса: русский (по умолчанию) и английский.

Правило: никаких литералов строк в виджетах — только отсюда. Это упрощает
вычитку текста и локализацию.

Механизм языка. Русские значения объявлены обычными константами модуля (их
видит mypy и любой статический анализ). `set_language("en")` подменяет их
английскими из словаря `_EN`, а `set_language("ru")` возвращает исходный
русский снимок. Потребители по-прежнему обращаются к `strings.ИМЯ`, но
получают значение на выбранном языке. Словари (TAB_NAMES, THEME_MODES,
PALETTES, LANGUAGES) подменяются целиком.

Важно: язык применяется ДО создания виджетов (см. `main.py`), иначе уже
построенные подписи останутся на прежнем языке.
"""
from __future__ import annotations

import copy
import re
from typing import Any

#: Языки, на которые переведён интерфейс.
SUPPORTED_LANGUAGES: tuple[str, ...] = ("ru", "en")

#: Текущий язык интерфейса.
_LANG = "ru"

APP_TITLE = "Veneer — менеджер кастомизации Windows 10"
APP_NAME = "Veneer"
PALETTE_TOOLTIP = "Цветовая палитра интерфейса"

TAB_NAMES: dict[str, str] = {
    "themes": "Темы",
    "taskbar": "Панель задач",
    "icons": "Иконки",
    "cursors": "Курсоры",
    "sounds": "Звуки",
    "wallpaper": "Обои",
    "snapshots": "Снапшоты",
}

HEADER_KERNEL_OK = "Ядро: подключено"
HEADER_KERNEL_DOWN = "Ядро: недоступно (только каталог)"
KERNEL_DOWN_COMPAT = "Ядро недоступно: проверка совместимости не выполнена. Применение отключено."

THEME_MODES: dict[str, str] = {
    "light": "Светлая",
    "dark": "Тёмная",
    "system": "Как в системе",
}

PALETTES: dict[str, str] = {
    "neon": "Неон",
    "aurora": "Аврора",
    "ember": "Янтарь",
    "graphite": "Графит",
}
HEADER_PALETTE_LABEL = "Палитра"
HEADER_LANGUAGE_LABEL = "Язык"

#: Подписи языков: «ru»/«en» всегда на самом языке, «system» переводится.
LANGUAGES: dict[str, str] = {
    "system": "Как в системе",
    "ru": "Русский",
    "en": "English",
}

APP_SUBTITLE = "менеджер кастомизации Windows 10"

CARD_APPLY = "Применить"
CARD_NO_PACKAGE = "Ссылка на пакет не найдена — применять нечего"
CARD_AUTHOR = "Автор"
CARD_SOURCE = "Источник"
CARD_RATING = "Рейтинг"
CARD_UPDATED = "обновлено"
CARD_BADGE_OK = "совместимо"
CARD_BADGE_WARN = "с предупреждением"
CARD_BADGE_DENY = "не совместимо"
CARD_BADGE_UNKNOWN = "версия не указана"
CARD_BADGE_UNAVAILABLE = "модуль недоступен"
CARD_BADGE_EXTERNAL = "требует внешний движок"
CARD_PREVIEW_UNAVAILABLE = "превью недоступно"
CARD_NO_PARSER = "Для этой категории нет парсера пакета — применять нечего"
CARDS_LIMIT = "Показаны первые {shown} из {total} карточек — уточните поиск, чтобы увидеть остальные."

SEARCH_PLACEHOLDER = "Поиск по названию или автору…"
CRAWL_BUTTON = "Обновить каталог"
CRAWL_RUNNING = "Краулинг источников…"
CRAWL_FAILED = "Краулинг: ошибка — {message}"
CRAWL_DONE = "Каталог обновлён: +{total} карточек."
CRAWL_SKIPPED = " Недоступны: "
JOURNAL_STATUS = "Журнал: {action} / {category} / {title} — {status} (снапшот {snapshot})"

EMPTY_CATALOG = "Каталог пуст. Нажмите «Обновить», чтобы выполнить краулинг источников."
EMPTY_CATALOG_OFFLINE = "Нет доступных источников. Проверьте сеть; недоступные источники помечены серым."

APPLY_TITLE = "Применение"
APPLY_STEP_PREPARE = "Подготовка пакета (скачивание и распаковка)"
APPLY_STEP_SNAPSHOT = "Снапшот системы"
APPLY_STEP_COMPAT = "Проверка совместимости"
APPLY_STEP_FILES = "Файлы в рабочую папку"
APPLY_STEP_APPLY = "Применение через ядро"
APPLY_STEP_BROADCAST = "Оповещение системы"
APPLY_CANCEL = "Отменить"
APPLY_CANCEL_HINT = "Отмена доступна на этапе загрузки: внутри вызова ядра прервать нельзя"
APPLY_SUCCESS = "Успешно"
APPLY_ROLLBACK = "Откатить"
APPLY_FAILED = "Ошибка применения"
APPLY_AUTO_ROLLBACK = "Сбой на промежуточном шаге — выполнен автоматический откат."
APPLY_WARN_CONFIRM = "Подтвердить и применить"
APPLY_CLOSE = "Закрыть"
APPLY_NO_LINK = "У этой карточки нет ссылки на скачивание — применить нечего."
APPLY_CANCELLED_BY_USER = "Отменено пользователем"
APPLY_CANCELLING = "Отмена…"
APPLY_UNEXPECTED = "Непредвиденная ошибка"
APPLY_STEPS_PREFIX = "Шаги"
APPLY_SNAPSHOT_PREFIX = "Снапшот"
APPLY_WARNINGS_PREFIX = "Замечания по пакету"
APPLY_ROLLBACK_DONE = "Откат выполнен."
APPLY_ROLLBACK_FAILED = "Откат с ошибками"
APPLY_ROLLBACK_ERROR = "Откат не выполнен"

LANGUAGE_RESTART_HINT = "Язык изменён — перезапустите Veneer, чтобы применить."

#: Стадии конвейера подготовки пакета (packages/resolve.py, orchestrator).
PIPELINE_PREPARE = "Подготовка пакета"
PIPELINE_UNPACK = "Распаковка пакета"
PIPELINE_PARSE = "Разбор содержимого пакета"
PIPELINE_DOWNLOAD_PREFIX = "Скачивание пакета: "
PIPELINE_DOWNLOAD_KB = " КБ"
PIPELINE_COMPAT = "Проверка совместимости"
PIPELINE_APPLY = "Применение через ядро (снапшот → шаги)"
PIPELINE_JOURNAL = "Журналирование"
PIPELINE_CONFIRM_SUFFIX = " Требуется подтверждение."

DENY_TITLE = "Применение запрещено"
WIN11_MESSAGE = "Обнаружена Windows 11. Veneer поддерживает только Windows 10."

HOOK_STEP_TITLE = "Хук темы (.msstyles)"
HOOK_NOT_INSTALLED_Q = (
    "Для применения неподписанного стиля .msstyles нужен хук темы Veneer.\n"
    "Он копирует DLL в System32, прописывает загрузку в процесс входа в систему "
    "и подменяет прокси визуальных стилей. Нужны права администратора, после "
    "установки потребуется перезагрузка.\n\nУстановить хук темы сейчас?"
)
HOOK_FOREIGN_NOTE = (
    "В системе уже есть другой хук темы ({dlls}) — он будет заменён нашим "
    "VeneerThemeHook.dll (в снапшоте сохранится прежняя настройка, откат вернёт её)."
)
HOOK_INSTALLED_REBOOT = (
    "Хук темы установлен (снапшот: {snapshot}). Перезагрузите систему и примените "
    "стиль ещё раз — до перезагрузки Windows не примет неподписанный .msstyles."
)
HOOK_REBOOT_REQUIRED = (
    "Хук темы установлен, но ещё не загружен. Перезагрузите систему и примените "
    "стиль ещё раз."
)
HOOK_INSTALL_FAILED = "Установка хука темы не выполнена"
HOOK_INSTALL_FAILED_TEXT = "Установка хука темы не выполнена: {message}"
HOOK_STATUS_UNAVAILABLE = "Состояние хука темы недоступно: {message}"

SNAPSHOTS_RESTORE = "Восстановить"
SNAPSHOTS_OPEN_FOLDER = "Открыть папку"
SNAPSHOTS_REFRESH = "Обновить"
SNAPSHOTS_HINT = "Снапшоты создаются автоматически перед каждым изменением системы."
SNAPSHOTS_ERROR = "Ошибка снапшотов"
SNAPSHOTS_RESTORE_FAILED = "Восстановление не выполнено"
SNAPSHOTS_RESTORED = "Восстановлено записей"
SNAPSHOTS_ERRORS = "Ошибки"
SNAPSHOTS_EMPTY = "Снапшотов пока нет — они создаются автоматически перед каждым изменением."
SNAPSHOTS_CONFIRM = "Восстановить систему из этого снапшота?"
SNAPSHOTS_ENTRIES = "записей"
SNAPSHOTS_SEPARATOR = "  •  "

EXPERIMENTAL_TITLE = "Экспериментальный режим"
EXPERIMENTAL_WARN = (
    "Замена системных DLL (imageres.dll) затрагивает защищённые файлы Windows (WRP).\n"
    "Будут выполнены: бэкап оригинала + точка восстановления.\n"
    "Подтвердите дважды, что понимаете риск."
)
EXPERIMENTAL_CONFIRM_1 = "Я понимаю риск"
EXPERIMENTAL_CONFIRM_2 = "Подтверждаю повторно: заменить"

SOURCE_UNAVAILABLE_NOTE = "Источник недоступен из вашей сети — пропущен (обход блокировок запрещён)."

# ── «О программе» ───────────────────────────────────────────────────────────
APP_VERSION = "0.2.0"
APP_REPO = "AshSlave1/Veneer"
ABOUT_BUTTON = "О программе"
ABOUT_TITLE = "О программе"
ABOUT_TAGLINE = "менеджер кастомизации Windows 10"
ABOUT_LICENSES_HEADING = "Лицензии"
ABOUT_LICENSE_MIT = "Код Veneer: Python-интерфейс и Rust-ядро — MIT."
ABOUT_LICENSE_HOOK = (
    "Хук тем .msstyles (VeneerThemeHook.dll, VeneerThemeProxy.dll):\n"
    "форк SecureUxTheme 4.0.0 под LGPL-2.1; исходники и изменения — в папке native/."
)
ABOUT_LICENSE_PHNT = "Заголовки phnt (native/phnt) — MIT, нужны только при сборке."
ABOUT_LICENSES_NOTE = "В собранном дистрибутиве тексты лицензий лежат в _internal\\licenses\\."
ABOUT_OPEN_REPO = "Репозиторий"
ABOUT_OPEN_LICENSE_MIT = "Текст MIT"
ABOUT_OPEN_LICENSE_LGPL = "Текст LGPL-2.1"
ABOUT_OPEN_NATIVE = "Исходники хука"
ABOUT_CLOSE = "Закрыть"

# ── Обновления (GitHub Releases) ────────────────────────────────────────────
UPDATE_TITLE = "Обновление Veneer"
UPDATE_CHECK_BUTTON = "Проверить обновления"
UPDATE_AVAILABLE_HINT = "Доступно обновление {version} — кнопка ↻ в шапке."
UPDATE_INSTALL = "Скачать и установить"
UPDATE_OPEN_PAGE = "Открыть страницу релиза"
UPDATE_CHECKING = "Проверка обновлений…"
UPDATE_UP_TO_DATE = "Установлена последняя версия ({version})."
UPDATE_AVAILABLE = "Доступна версия {version} (сейчас {current}). Скачать и установить?"
UPDATE_FAILED = "Не удалось проверить обновления: {message}"
UPDATE_DOWNLOADING = "Загрузка обновления…"
UPDATE_DOWNLOAD_FAILED = "Не удалось скачать обновление: {message}"
UPDATE_NO_ASSET = "В релизе нет подходящего файла для установки."
UPDATE_STARTED = "Запускаю установщик — Veneer закроется."
UPDATE_NEWER_RUNNING = "Установлена более новая версия ({version})."

#: Имена, которые не являются переводимыми строками (коды, версии, флаги).
_NOT_TRANSLATABLE: frozenset[str] = frozenset({"SUPPORTED_LANGUAGES"})

#: Снимок русских значений: с него восстанавливаем язык «ru».
_RU_SNAPSHOT: dict[str, Any] = {
    k: copy.deepcopy(v)
    for k, v in list(globals().items())
    if k.isupper() and not k.startswith("_") and k not in _NOT_TRANSLATABLE
}

# ── Английский перевод ──────────────────────────────────────────────────────
_EN: dict[str, Any] = {
    "APP_TITLE": "Veneer — Windows 10 customization manager",
    "APP_NAME": "Veneer",
    "PALETTE_TOOLTIP": "Interface colour palette",
    "TAB_NAMES": {
        "themes": "Themes",
        "taskbar": "Taskbar",
        "icons": "Icons",
        "cursors": "Cursors",
        "sounds": "Sounds",
        "wallpaper": "Wallpapers",
        "snapshots": "Snapshots",
    },
    "HEADER_KERNEL_OK": "Kernel: connected",
    "HEADER_KERNEL_DOWN": "Kernel: unavailable (catalog only)",
    "KERNEL_DOWN_COMPAT": (
        "The kernel is unavailable: the compatibility check was not performed. "
        "Applying is disabled."
    ),
    "THEME_MODES": {"light": "Light", "dark": "Dark", "system": "System"},
    "PALETTES": {"neon": "Neon", "aurora": "Aurora", "ember": "Ember", "graphite": "Graphite"},
    "HEADER_PALETTE_LABEL": "Palette",
    "HEADER_LANGUAGE_LABEL": "Language",
    "LANGUAGES": {"system": "System", "ru": "Русский", "en": "English"},
    "APP_SUBTITLE": "Windows 10 customization manager",
    "CARD_APPLY": "Apply",
    "CARD_NO_PACKAGE": "No package link found — nothing to apply",
    "CARD_AUTHOR": "Author",
    "CARD_SOURCE": "Source",
    "CARD_RATING": "Rating",
    "CARD_UPDATED": "updated",
    "CARD_BADGE_OK": "compatible",
    "CARD_BADGE_WARN": "with a warning",
    "CARD_BADGE_DENY": "not compatible",
    "CARD_BADGE_UNKNOWN": "version not specified",
    "CARD_BADGE_UNAVAILABLE": "module unavailable",
    "CARD_BADGE_EXTERNAL": "requires an external engine",
    "CARD_PREVIEW_UNAVAILABLE": "preview unavailable",
    "CARD_NO_PARSER": "No package parser for this category — nothing to apply",
    "CARDS_LIMIT": "Showing the first {shown} of {total} cards — refine your search to see the rest.",
    "SEARCH_PLACEHOLDER": "Search by title or author…",
    "CRAWL_BUTTON": "Refresh catalog",
    "CRAWL_RUNNING": "Crawling sources…",
    "CRAWL_FAILED": "Crawl failed: {message}",
    "CRAWL_DONE": "Catalog refreshed: +{total} cards.",
    "CRAWL_SKIPPED": " Unavailable: ",
    "JOURNAL_STATUS": "Journal: {action} / {category} / {title} — {status} (snapshot {snapshot})",
    "EMPTY_CATALOG": "The catalog is empty. Press “Refresh” to crawl the sources.",
    "EMPTY_CATALOG_OFFLINE": "No sources available. Check your network; unavailable sources are greyed out.",
    "APPLY_TITLE": "Applying",
    "APPLY_STEP_PREPARE": "Preparing the package (download and unpack)",
    "APPLY_STEP_SNAPSHOT": "System snapshot",
    "APPLY_STEP_COMPAT": "Compatibility check",
    "APPLY_STEP_FILES": "Files into the working folder",
    "APPLY_STEP_APPLY": "Applying via the kernel",
    "APPLY_STEP_BROADCAST": "Notifying the system",
    "APPLY_CANCEL": "Cancel",
    "APPLY_CANCEL_HINT": (
        "Cancelling works during the download stage only: a running kernel call cannot be interrupted"
    ),
    "APPLY_SUCCESS": "Succeeded",
    "APPLY_ROLLBACK": "Roll back",
    "APPLY_FAILED": "Applying failed",
    "APPLY_AUTO_ROLLBACK": "A step failed midway — an automatic rollback has been performed.",
    "APPLY_WARN_CONFIRM": "Confirm and apply",
    "APPLY_CLOSE": "Close",
    "APPLY_NO_LINK": "This card has no download link — nothing to apply.",
    "APPLY_CANCELLED_BY_USER": "Cancelled by the user",
    "APPLY_CANCELLING": "Cancelling…",
    "APPLY_UNEXPECTED": "Unexpected error",
    "APPLY_STEPS_PREFIX": "Steps",
    "APPLY_SNAPSHOT_PREFIX": "Snapshot",
    "APPLY_WARNINGS_PREFIX": "Package warnings",
    "APPLY_ROLLBACK_DONE": "Rollback complete.",
    "APPLY_ROLLBACK_FAILED": "Rollback finished with errors",
    "APPLY_ROLLBACK_ERROR": "Rollback did not complete",
    "LANGUAGE_RESTART_HINT": "Language changed — restart Veneer to apply.",
    "PIPELINE_PREPARE": "Preparing the package",
    "PIPELINE_UNPACK": "Unpacking the package",
    "PIPELINE_PARSE": "Parsing the package contents",
    "PIPELINE_DOWNLOAD_PREFIX": "Downloading the package: ",
    "PIPELINE_DOWNLOAD_KB": " KB",
    "PIPELINE_COMPAT": "Compatibility check",
    "PIPELINE_APPLY": "Applying via the kernel (snapshot → steps)",
    "PIPELINE_JOURNAL": "Journaling",
    "PIPELINE_CONFIRM_SUFFIX": " Confirmation is required.",
    "DENY_TITLE": "Applying is not allowed",
    "WIN11_MESSAGE": "Windows 11 detected. Veneer supports Windows 10 only.",
    "HOOK_STEP_TITLE": "Theme hook (.msstyles)",
    "HOOK_NOT_INSTALLED_Q": (
        "Applying an unsigned .msstyles style requires the Veneer theme hook.\n"
        "It copies a DLL into System32, registers it for the sign-in process and "
        "replaces the visual-style proxy. Administrator rights are required, and a "
        "reboot follows the installation.\n\nInstall the theme hook now?"
    ),
    "HOOK_FOREIGN_NOTE": (
        "Another theme hook is already present ({dlls}) — it will be replaced with our "
        "VeneerThemeHook.dll (the previous setting is captured in a snapshot, and a "
        "rollback restores it)."
    ),
    "HOOK_INSTALLED_REBOOT": (
        "The theme hook is installed (snapshot: {snapshot}). Reboot and apply the style "
        "once more — until the reboot Windows will not accept an unsigned .msstyles."
    ),
    "HOOK_REBOOT_REQUIRED": (
        "The theme hook is installed but not loaded yet. Reboot and apply the style once more."
    ),
    "HOOK_INSTALL_FAILED": "Theme hook installation failed",
    "HOOK_INSTALL_FAILED_TEXT": "Theme hook installation failed: {message}",
    "HOOK_STATUS_UNAVAILABLE": "Theme hook status unavailable: {message}",
    "SNAPSHOTS_RESTORE": "Restore",
    "SNAPSHOTS_OPEN_FOLDER": "Open folder",
    "SNAPSHOTS_REFRESH": "Refresh",
    "SNAPSHOTS_HINT": "Snapshots are taken automatically before every system change.",
    "SNAPSHOTS_ERROR": "Snapshot error",
    "SNAPSHOTS_RESTORE_FAILED": "Restore failed",
    "SNAPSHOTS_RESTORED": "Entries restored",
    "SNAPSHOTS_ERRORS": "Errors",
    "SNAPSHOTS_EMPTY": "No snapshots yet — they are created automatically before every change.",
    "SNAPSHOTS_CONFIRM": "Restore the system from this snapshot?",
    "SNAPSHOTS_ENTRIES": "entries",
    "SNAPSHOTS_SEPARATOR": "  •  ",
    "EXPERIMENTAL_TITLE": "Experimental mode",
    "EXPERIMENTAL_WARN": (
        "Replacing a system DLL (imageres.dll) touches Windows protected files (WRP).\n"
        "The following will be done: a backup of the original + a restore point.\n"
        "Confirm twice that you understand the risk."
    ),
    "EXPERIMENTAL_CONFIRM_1": "I understand the risk",
    "EXPERIMENTAL_CONFIRM_2": "Confirming again: replace",
    "SOURCE_UNAVAILABLE_NOTE": (
        "The source is unreachable from your network — skipped "
        "(circumventing blocks is not allowed)."
    ),
    "APP_VERSION": "0.2.0",
    "APP_REPO": "AshSlave1/Veneer",
    "ABOUT_BUTTON": "About",
    "ABOUT_TITLE": "About",
    "ABOUT_TAGLINE": "Windows 10 customization manager",
    "ABOUT_LICENSES_HEADING": "Licences",
    "ABOUT_LICENSE_MIT": "Veneer code: the Python UI and the Rust core — MIT.",
    "ABOUT_LICENSE_HOOK": (
        "The .msstyles theme hook (VeneerThemeHook.dll, VeneerThemeProxy.dll):\n"
        "a fork of SecureUxTheme 4.0.0 under LGPL-2.1; sources and changes live in native/."
    ),
    "ABOUT_LICENSE_PHNT": "phnt headers (native/phnt) — MIT, needed at build time only.",
    "ABOUT_LICENSES_NOTE": "In a built distribution the licence texts are under _internal\\licenses\\.",
    "ABOUT_OPEN_REPO": "Repository",
    "ABOUT_OPEN_LICENSE_MIT": "MIT text",
    "ABOUT_OPEN_LICENSE_LGPL": "LGPL-2.1 text",
    "ABOUT_OPEN_NATIVE": "Hook sources",
    "ABOUT_CLOSE": "Close",
    "UPDATE_TITLE": "Veneer update",
    "UPDATE_CHECK_BUTTON": "Check for updates",
    "UPDATE_AVAILABLE_HINT": "An update is available: {version} — use the ↻ button in the header.",
    "UPDATE_INSTALL": "Download and install",
    "UPDATE_OPEN_PAGE": "Open the release page",
    "UPDATE_CHECKING": "Checking for updates…",
    "UPDATE_UP_TO_DATE": "You have the latest version ({version}).",
    "UPDATE_AVAILABLE": "Version {version} is available (you have {current}). Download and install?",
    "UPDATE_FAILED": "Could not check for updates: {message}",
    "UPDATE_DOWNLOADING": "Downloading the update…",
    "UPDATE_DOWNLOAD_FAILED": "Could not download the update: {message}",
    "UPDATE_NO_ASSET": "The release has no suitable file to install.",
    "UPDATE_STARTED": "Starting the installer — Veneer will close.",
    "UPDATE_NEWER_RUNNING": "A newer version ({version}) is installed.",
}


def language() -> str:
    """Текущий язык интерфейса («ru» или «en»)."""
    return _LANG


def set_language(lang: str) -> None:
    """Переключить язык: русский снимок восстанавливается целиком, остальное — из `_EN`.

    Неизвестное значение — возврат к русскому (язык по умолчанию), без исключения:
    битая настройка не должна ронять запуск приложения.
    """
    global _LANG
    code = lang if lang in SUPPORTED_LANGUAGES else "ru"
    source = _RU_SNAPSHOT if code == "ru" else {**_RU_SNAPSHOT, **_EN}
    for name, value in source.items():
        globals()[name] = copy.deepcopy(value) if isinstance(value, dict) else value
    _LANG = code


def kernel_message(message: str) -> str:
    """Перевести сообщение ядра (Rust) для английского интерфейса.

    Тексты ядра формируются на русском и приходят готовой строкой. Точных
    совпадений мало (в них подставляются значения), поэтому работаем по
    шаблонам: сначала точный перевод, затем регулярки с сохранением чисел и
    имён. Нераспознанное сообщение остаётся как есть — лучше честный русский
    текст, чем выдуманный английский.
    """
    if _LANG == "ru" or not message:
        return message
    exact = _MESSAGES_EN.get(message)
    if exact is not None:
        return exact
    for pattern, template in _MESSAGE_PATTERNS_EN:
        m = pattern.search(message)
        if m is not None:
            return template.format(**{k: v for k, v in m.groupdict().items() if v is not None})
    return message


#: Точные переводы сообщений ядра (без подстановок).
_MESSAGES_EN: dict[str, str] = {
    "Акцентный цвет применён.": "Accent colour applied.",
    "Иконка ярлыка обновлена.": "Shortcut icon updated.",
    "Icon pack применён к доступным ярлыкам.": "The icon pack was applied to the available shortcuts.",
    "Штатный .theme применён по секциям.": "The stock .theme was applied section by section.",
    "Обои применены.": "Wallpaper applied.",
    "Хук темы установлен и уже активен. Стили применяются в один клик.": (
        "The theme hook is installed and already active. Styles apply in one click."
    ),
    "Хук темы снят.": "The theme hook was removed.",
    "Стиль применён.": "Style applied.",
    "хук темы активен": "the theme hook is active",
    "хук темы установлен, но ещё не загружен: нужна перезагрузка": (
        "the theme hook is installed but not loaded yet: a reboot is required"
    ),
    "хук темы не установлен": "the theme hook is not installed",
    "хук темы установлен не полностью: переустановите": (
        "the theme hook is only partially installed: reinstall it"
    ),
    "не установлен": "not installed",
    "перезагрузка": "reboot",
}

#: Шаблонные переводы: (регулярка с именованными группами, шаблон .format).
_MESSAGE_PATTERNS_EN: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"Обнаружена Windows 11\. Veneer поддерживает только Windows 10.*",
            re.DOTALL,
        ),
        "Windows 11 detected. Veneer supports Windows 10 only — applying was declined so the "
        "system is not damaged.",
    ),
    (
        re.compile(
            r"Сборка системы (?P<build>\d+) старше минимально проверенной \(1903/18362\)\..*",
            re.DOTALL,
        ),
        "The system build {build} is older than the minimum verified one (1903/18362). "
        "Artefacts are possible.",
    ),
    (
        re.compile(r"Целевая версия Windows для этого пакета не указана автором \(unknown\)\..*", re.DOTALL),
        "The author did not specify the target Windows version for this package (unknown). "
        "Apply only with confirmation.",
    ),
    (
        re.compile(
            r"Пакет предназначен для Windows 11 \((?P<target>[^)]+)\), ваша система — Windows 10 "
            r"\(build (?P<build>\d+)\)\..*",
            re.DOTALL,
        ),
        "The package targets Windows 11 ({target}), your system is Windows 10 (build {build}). "
        "Content for a different Windows family: applying is not allowed.",
    ),
    (
        re.compile(
            r"Пакет создан для Windows (?P<target>\S+) \(build (?P<tb>\d+)\), ваша система — "
            r"build (?P<build>\d+)\..*",
            re.DOTALL,
        ),
        "The package was built for Windows {target} (build {tb}), your system is build {build}. "
        "Content NEWER than the system: applying is not allowed.",
    ),
    (
        re.compile(
            r"Пакет для более старой Windows \((?P<target>[^)]+)\)\. Возможны визуальные артефакты\.(?:"
            r" Дополнительно: DPI = (?P<dpi>\d+)% —.*)?",
            re.DOTALL,
        ),
        "The package targets an older Windows ({target}). Visual artefacts are possible.",
    ),
    (
        re.compile(r"DPI = (?P<dpi>\d+)%: проверьте чёткость стиля после применения\.", re.DOTALL),
        "DPI = {dpi}%: check how sharp the style looks after applying.",
    ),
    (
        re.compile(r"Нераспознанная целевая версия «(?P<target>[^»]+)» — трактуем как unknown\.", re.DOTALL),
        "Unrecognised target version “{target}” — treating it as unknown.",
    ),
]
