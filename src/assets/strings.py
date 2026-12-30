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
    "presets": "Пресеты",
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

TASKBAR_TWEAKS_TITLE = "Быстрые твики панели задач"
TASKBAR_TWEAKS_DESC = (
    "Настройки применяются через реестр пользователя и могут потребовать перезапуска Проводника."
)
TASKBAR_SMALL_ICONS = "Маленькие значки"
TASKBAR_GLOM_ALWAYS = "Всегда объединять кнопки"
TASKBAR_TRANSPARENCY = "Прозрачность панели"
TASKBAR_SHOW_SECONDS = "Секунды в часах"
TASKBAR_APPLY = "Применить твики"
TASKBAR_DRY_RUN = "Только показать план (dry-run)"
TASKBAR_PLAN_READY = "План готов; системные настройки не изменены."
TASKBAR_APPLIED = "Настройки панели задач применены."
TASKBAR_FAILED = "Не удалось применить настройки панели задач: {message}"

CARD_APPLY = "Применить"
CARD_REMOVE = "Снять"
CARD_INSTALLED = "установлено"
CARD_INSTALLED_TOOLTIP = "Установлено (снапшот {snapshot}) — «Снять» вернёт систему к состоянию до установки."
CARD_REMOVE_CONFIRM_TITLE = "Снятие"
CARD_REMOVE_CONFIRM = "Снять «{title}» и вернуть систему к состоянию до установки?"
CARD_REMOVED = "Снято: {title}."
CARD_REMOVE_FAILED = "Не удалось снять: {message}"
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
#: Сортировка и фильтры каталога (3.8): подписи выпадающих списков.
CATALOG_SORT_LABEL = "Сортировка"
CATALOG_SORT: dict[str, str] = {
    "rating": "По рейтингу",
    "name": "По названию",
    "added": "По дате добавления",
    "source": "По источнику",
    "compat": "По совместимости",
    "applicable": "Сначала применимые",
}
CATALOG_OS_LABEL = "ОС"
CATALOG_OS_FILTER: dict[str, str] = {
    "any": "Любая ОС",
    "win10": "Windows 10",
    "win11": "Windows 11",
}
CATALOG_LINK_LABEL = "Ссылка"
CATALOG_LINK_FILTER: dict[str, str] = {
    "any": "Любая ссылка",
    "with": "Есть пакет",
    "without": "Без пакета",
}
CATALOG_SOURCE_LABEL = "Источник"
CATALOG_SOURCE_ANY = "Все источники"
CATALOG_INSTALLED_LABEL = "Установка"
CATALOG_INSTALLED_FILTER: dict[str, str] = {
    "any": "Все",
    "yes": "Установленные",
    "no": "Не установленные",
}
CATALOG_FILTERS_RESET = "Сбросить фильтры"
EMPTY_CATALOG_FILTERED = "Под текущие фильтры ничего не подходит — ослабьте условия или сбросьте фильтры."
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
PACKAGE_PREVIEW_LOADING = "Подготовка предпросмотра пакета…"
PACKAGE_PREVIEW_TITLE = "Предпросмотр пакета"
PACKAGE_PREVIEW_FILES = "Файлов в пакете"
PACKAGE_PREVIEW_MORE = "… и ещё {count}"
PACKAGE_PREVIEW_CONFIRM_TITLE = "Подтвердить применение"
PACKAGE_PREVIEW_CONFIRM = "Пакет подготовлен. Применить его к системе?"
PACKAGE_PREVIEW_SOURCE = "Источник"
PACKAGE_PREVIEW_SELECTED = "Применяемый файл"
PACKAGE_PREVIEW_SOUND_EVENTS = "Системные события звуков"
PACKAGE_PREVIEW_CURSOR_ROLES = "Роли курсоров"
PACKAGE_PREVIEW_MSSTYLES = "Стиль применится через хук темы (.msstyles)"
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
SNAPSHOTS_OPEN_FOLDER_FAILED = "Не удалось открыть папку снапшотов: {message}"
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

PRESETS_TITLE = "Пресеты"
PRESETS_HINT = (
    "Пресет — набор «тема + курсоры + обои + звуки + иконки», который применяется "
    "разом через обычные шаги и откатывается одним действием."
)
PRESETS_EMPTY = "Пресетов пока нет. Соберите из текущего состояния или импортируйте файлом."
PRESETS_CREATE_FROM_STATE = "Собрать из текущего состояния"
PRESETS_IMPORT = "Импорт из файла"
PRESETS_EXPORT = "Экспорт в файл"
PRESETS_DELETE = "Удалить"
PRESETS_APPLY = "Применить пресет"
PRESETS_REFRESH = "Обновить"
PRESETS_NAME_TITLE = "Имя пресета"
PRESETS_NAME_PROMPT = "Как назвать пресет?"
PRESETS_DEFAULT_NAME = "Мой пресет"
PRESETS_CREATED = "Пресет создан: {name} ({count} элементов)"
PRESETS_CREATED_MISSING = "Пресет создан: {name}. Не найдены в каталоге: {missing}"
PRESETS_NOTHING_INSTALLED = "В системе пока нет установленных элементов — собирать нечего."
PRESETS_APPLIED = "Пресет применён: {count} элементов"
PRESETS_APPLY_FAILED = "Пресет не применён полностью"
PRESETS_APPLYING = "Применяю: {name}"
PRESETS_DONE_TITLE = "Пресет применён"
PRESETS_EMPTY_APPLY = "В пресете нет элементов — применять нечего."
PRESETS_IMPORT_INVALID = "Не удалось прочитать пресет: {reason}"
PRESETS_IMPORTED = "Пресет импортирован: {name}"
PRESETS_EXPORTED = "Пресет экспортирован: {path}"
PRESETS_EXPORT_FAILED = "Не удалось экспортировать пресет: {message}"
PRESETS_DELETE_CONFIRM_TITLE = "Удалить пресет"
PRESETS_DELETE_CONFIRM = "Удалить пресет «{name}»?"
PRESETS_DELETED = "Пресет удалён: {name}"
PRESETS_APPLY_CONFIRM_TITLE = "Применить пресет"
PRESETS_APPLY_CONFIRM = (
    "Применить пресет «{name}» ({count} элементов)? Каждый элемент сначала изменит систему, "
    "затем можно откатить всё одним действием."
)
PRESETS_SELECTED = "Выбрано"
PRESETS_SCROLL = "Пресеты"
PRESETS_ITEMS_HEADER = "Состав пресета"
PRESETS_APPLY_NOTE = "Применение идёт в фоне; при сбое уже применённое откатывается автоматически."
PRESETS_MISSING = "нет в каталоге"

# ── Диагностика и «откатить последнее» (3.11) ───────────────────────────────
DIAG_EXPORT_BUTTON = "Экспорт диагностики"
DIAG_EXPORT_TITLE = "Сохранить отчёт диагностики"
DIAG_EXPORTED = "Диагностика сохранена: {path}"
DIAG_EXPORT_FAILED = "Не удалось сохранить диагностику: {message}"
DIAG_ERROR_TITLE = "Отчёт об ошибке"
ROLLBACK_LAST_BUTTON = "Откатить последнее"
ROLLBACK_LAST_CONFIRM_TITLE = "Откатить последнее"
ROLLBACK_LAST_CONFIRM = "Откатить последнее изменение: {title} ({category})?"
ROLLBACK_LAST_NOTHING = "Откатывать нечего — успешных установок в журнале нет."
ROLLBACK_LAST_DONE = "Откат выполнен: {title}."
ROLLBACK_LAST_FAILED = "Откат не выполнен: {message}"
FILE_INSTALL_BUTTON = "Из файла"
FILE_INSTALL_TITLE = "Применить локальный пакет"
FILE_INSTALL_FILTER = "Пакеты (*.zip *.theme *.msstyles *.cur *.ani *.wav);;Все файлы (*.*)"
FILE_INSTALL_MISSING = "Файл не найден: {path}"
ERRORS_DOCS_HINT = "Подробнее: {url}"
ERRORS_DOCS_URL = "https://github.com/AshSlave1/Veneer/blob/main/docs/QA-REPORT.md"
ERRORS_HINT_NETWORK = (
    "Не удалось получить пакет: проверьте подключение к сети и повторите. "
    "Для GitHub можно включить зеркала в настройках источников."
)
ERRORS_HINT_ADMIN = (
    "Нужны права администратора: перезапустите Veneer от имени администратора и повторите."
)
ERRORS_HINT_HOOK = (
    "Для «голых» .msstyles нужен хук темы Veneer: установите его (нужны права "
    "администратора) и перезагрузитесь — см. docs/THEMES.md."
)
ERRORS_HINT_COMPAT = (
    "Пакет не подходит текущей версии Windows или требует внешнего движка — "
    "выберите совместимую карточку."
)
ERRORS_HINT_GENERIC = "Если не получается повторить — выгрузите диагностику и приложите отчёт."
ERRORS_HOOK_DOCS_URL = "https://github.com/AshSlave1/Veneer/blob/main/docs/THEMES.md"
# ── Горячие клавиши (3.11) ─────────────────────────────────────────────────
SHORTCUT_FOCUS_SEARCH = "Ctrl+F"
SHORTCUT_FOCUS_SEARCH_HINT = "Поиск по каталогу текущей вкладки"
SHORTCUT_TAB_HINT = "Перейти к вкладке по номеру (Ctrl+1…Ctrl+9)"
PRESETS_ADD_FROM_CATALOG = "Добавить из каталога"
PRESETS_REMOVE_ITEM = "Убрать из пресета"
PRESETS_CATALOG_TITLE = "Добавить элементы из каталога"
PRESETS_CATALOG_SEARCH = "Поиск по названию или автору"
PRESETS_CATALOG_ALL = "Все категории"
PRESETS_CATALOG_EMPTY = "В каталоге ничего не найдено."
PRESETS_ADD = "Добавить"
PRESETS_CANCEL = "Отмена"
PRESETS_ADDED = "Добавлено элементов: {count}"
PRESETS_REMOVED = "Элемент убран из пресета"
PRESETS_DUPLICATE = "Такой элемент уже есть в пресете"
PRESETS_EDIT_HINT = "Состав можно править: добавьте карточки из каталога или уберите лишние."
PRESETS_NAME_EMPTY = "Имя пресета не может быть пустым."

SOURCE_TIMEOUT_NOTE = (
    "источник не ответил за {timeout:.0f} c — пропущен (обход блокировок запрещён)"
)
SOURCE_NOT_CONFIGURED = "источник не настроен в config.json (укажите {fields}) — пропущен"

# ── «О программе» ───────────────────────────────────────────────────────────
APP_VERSION = "0.3.11"
USER_AGENT = f"Veneer/{APP_VERSION}"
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
_NOT_TRANSLATABLE: frozenset[str] = frozenset({"SUPPORTED_LANGUAGES", "USER_AGENT"})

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
        "presets": "Presets",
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
    "TASKBAR_TWEAKS_TITLE": "Quick taskbar tweaks",
    "TASKBAR_TWEAKS_DESC": "Settings use the user registry and may require restarting Explorer.",
    "TASKBAR_SMALL_ICONS": "Small icons",
    "TASKBAR_GLOM_ALWAYS": "Always combine buttons",
    "TASKBAR_TRANSPARENCY": "Taskbar transparency",
    "TASKBAR_SHOW_SECONDS": "Seconds in the clock",
    "TASKBAR_APPLY": "Apply tweaks",
    "TASKBAR_DRY_RUN": "Show plan only (dry run)",
    "TASKBAR_PLAN_READY": "Plan ready; system settings were not changed.",
    "TASKBAR_APPLIED": "Taskbar settings applied.",
    "TASKBAR_FAILED": "Could not apply taskbar settings: {message}",
    "CARD_APPLY": "Apply",
    "CARD_REMOVE": "Remove",
    "CARD_INSTALLED": "installed",
    "CARD_INSTALLED_TOOLTIP": "Installed (snapshot {snapshot}) — “Remove” reverts to the pre-install state.",
    "CARD_REMOVE_CONFIRM_TITLE": "Removing",
    "CARD_REMOVE_CONFIRM": "Remove “{title}” and restore the system to its pre-install state?",
    "CARD_REMOVED": "Removed: {title}.",
    "CARD_REMOVE_FAILED": "Could not remove: {message}",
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
    "CATALOG_SORT_LABEL": "Sort",
    "CATALOG_SORT": {
        "rating": "By rating",
        "name": "By title",
        "added": "By date added",
        "source": "By source",
        "compat": "By compatibility",
        "applicable": "Applicable first",
    },
    "CATALOG_OS_LABEL": "OS",
    "CATALOG_OS_FILTER": {
        "any": "Any OS",
        "win10": "Windows 10",
        "win11": "Windows 11",
    },
    "CATALOG_LINK_LABEL": "Link",
    "CATALOG_LINK_FILTER": {
        "any": "Any link",
        "with": "Has package",
        "without": "No package",
    },
    "CATALOG_SOURCE_LABEL": "Source",
    "CATALOG_SOURCE_ANY": "All sources",
    "CATALOG_INSTALLED_LABEL": "Install state",
    "CATALOG_INSTALLED_FILTER": {
        "any": "All",
        "yes": "Installed",
        "no": "Not installed",
    },
    "CATALOG_FILTERS_RESET": "Reset filters",
    "EMPTY_CATALOG_FILTERED": "Nothing matches the current filters — loosen them or reset the filters.",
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
    "PACKAGE_PREVIEW_LOADING": "Preparing package preview…",
    "PACKAGE_PREVIEW_TITLE": "Package preview",
    "PACKAGE_PREVIEW_FILES": "Files in package",
    "PACKAGE_PREVIEW_MORE": "… and {count} more",
    "PACKAGE_PREVIEW_CONFIRM_TITLE": "Confirm application",
    "PACKAGE_PREVIEW_CONFIRM": "The package is ready. Apply it to the system?",
    "PACKAGE_PREVIEW_SOURCE": "Source",
    "PACKAGE_PREVIEW_SELECTED": "Selected file",
    "PACKAGE_PREVIEW_SOUND_EVENTS": "Sound events",
    "PACKAGE_PREVIEW_CURSOR_ROLES": "Cursor roles",
    "PACKAGE_PREVIEW_MSSTYLES": "The style will be applied through the theme hook (.msstyles)",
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
    "SNAPSHOTS_OPEN_FOLDER_FAILED": "Could not open the snapshots folder: {message}",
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
    "PRESETS_TITLE": "Presets",
    "PRESETS_HINT": (
        "A preset is a set of theme + cursors + wallpaper + sounds + icons applied "
        "together through the usual steps and rolled back in one action."
    ),
    "PRESETS_EMPTY": "No presets yet. Build one from the current state or import a file.",
    "PRESETS_CREATE_FROM_STATE": "Build from current state",
    "PRESETS_IMPORT": "Import from file",
    "PRESETS_EXPORT": "Export to file",
    "PRESETS_DELETE": "Delete",
    "PRESETS_APPLY": "Apply preset",
    "PRESETS_REFRESH": "Refresh",
    "PRESETS_NAME_TITLE": "Preset name",
    "PRESETS_NAME_PROMPT": "Name the preset:",
    "PRESETS_DEFAULT_NAME": "My preset",
    "PRESETS_CREATED": "Preset created: {name} ({count} items)",
    "PRESETS_CREATED_MISSING": "Preset created: {name}. Not found in catalog: {missing}",
    "PRESETS_NOTHING_INSTALLED": "Nothing is installed in the system yet — nothing to build.",
    "PRESETS_APPLIED": "Preset applied: {count} items",
    "PRESETS_APPLY_FAILED": "Preset was not applied completely",
    "PRESETS_APPLYING": "Applying: {name}",
    "PRESETS_DONE_TITLE": "Preset applied",
    "PRESETS_EMPTY_APPLY": "The preset has no items — nothing to apply.",
    "PRESETS_IMPORT_INVALID": "Could not read the preset: {reason}",
    "PRESETS_IMPORTED": "Preset imported: {name}",
    "PRESETS_EXPORTED": "Preset exported: {path}",
    "PRESETS_EXPORT_FAILED": "Could not export the preset: {message}",
    "PRESETS_DELETE_CONFIRM_TITLE": "Delete preset",
    "PRESETS_DELETE_CONFIRM": "Delete the preset “{name}”?",
    "PRESETS_DELETED": "Preset deleted: {name}",
    "PRESETS_APPLY_CONFIRM_TITLE": "Apply preset",
    "PRESETS_APPLY_CONFIRM": (
        "Apply the preset “{name}” ({count} items)? Each item changes the system first; "
        "everything can then be rolled back in one action."
    ),
    "PRESETS_SELECTED": "Selected",
    "PRESETS_SCROLL": "Presets",
    "PRESETS_ITEMS_HEADER": "Preset contents",
    "PRESETS_APPLY_NOTE": (
        "Applying runs in the background; on failure, what was already applied is rolled back."
    ),
    "PRESETS_MISSING": "not in catalog",
    "PRESETS_ADD_FROM_CATALOG": "Add from catalog",
    "PRESETS_REMOVE_ITEM": "Remove from preset",
    "PRESETS_CATALOG_TITLE": "Add catalog items",
    "PRESETS_CATALOG_SEARCH": "Search by title or author",
    "PRESETS_CATALOG_ALL": "All categories",
    "PRESETS_CATALOG_EMPTY": "Nothing found in the catalog.",
    "PRESETS_ADD": "Add",
    "PRESETS_CANCEL": "Cancel",
    "PRESETS_ADDED": "Items added: {count}",
    "PRESETS_REMOVED": "Item removed from the preset",
    "PRESETS_DUPLICATE": "That item is already in the preset",
    "PRESETS_EDIT_HINT": "You can edit the contents: add catalog cards or remove extras.",
    "PRESETS_NAME_EMPTY": "The preset name cannot be empty.",
    "DIAG_EXPORT_BUTTON": "Export diagnostics",
    "DIAG_EXPORT_TITLE": "Save diagnostics report",
    "DIAG_EXPORTED": "Diagnostics saved: {path}",
    "DIAG_EXPORT_FAILED": "Could not save diagnostics: {message}",
    "DIAG_ERROR_TITLE": "Error report",
    "ROLLBACK_LAST_BUTTON": "Roll back last",
    "ROLLBACK_LAST_CONFIRM_TITLE": "Roll back last",
    "ROLLBACK_LAST_CONFIRM": "Roll back the last change: {title} ({category})?",
    "ROLLBACK_LAST_NOTHING": "Nothing to roll back — no successful installs in the journal.",
    "ROLLBACK_LAST_DONE": "Rolled back: {title}.",
    "ROLLBACK_LAST_FAILED": "Rollback failed: {message}",
    "FILE_INSTALL_BUTTON": "From file",
    "FILE_INSTALL_TITLE": "Apply a local package",
    "FILE_INSTALL_FILTER": "Packages (*.zip *.theme *.msstyles *.cur *.ani *.wav);;All files (*.*)",
    "FILE_INSTALL_MISSING": "File not found: {path}",
    "ERRORS_DOCS_HINT": "More info: {url}",
    "ERRORS_DOCS_URL": "https://github.com/AshSlave1/Veneer/blob/main/docs/QA-REPORT.md",
    "ERRORS_HINT_NETWORK": (
        "Could not fetch the package: check your connection and try again. "
        "For GitHub you can enable mirrors in the source settings."
    ),
    "ERRORS_HINT_ADMIN": (
        "Administrator rights are required: restart Veneer as administrator and try again."
    ),
    "ERRORS_HINT_HOOK": (
        "Bare .msstyles files need the Veneer theme hook: install it (administrator "
        "rights required) and reboot — see docs/THEMES.md."
    ),
    "ERRORS_HINT_COMPAT": (
        "The package does not fit this Windows version or needs an external engine — "
        "pick a compatible card."
    ),
    "ERRORS_HINT_GENERIC": (
        "If you cannot repeat the action, export diagnostics and attach the report."
    ),
    "ERRORS_HOOK_DOCS_URL": "https://github.com/AshSlave1/Veneer/blob/main/docs/THEMES.md",
    "SHORTCUT_FOCUS_SEARCH": "Ctrl+F",
    "SHORTCUT_FOCUS_SEARCH_HINT": "Search the catalog of the current tab",
    "SHORTCUT_TAB_HINT": "Switch to a tab by number (Ctrl+1…Ctrl+9)",
    "SOURCE_TIMEOUT_NOTE": (
        "the source did not respond within {timeout:.0f} s — skipped "
        "(circumventing blocks is not allowed)"
    ),
    "SOURCE_NOT_CONFIGURED": (
        "the source is not configured in config.json (set {fields}) — skipped"
    ),
    "APP_VERSION": "0.3.11",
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


def kernel_message(message: str, _depth: int = 0) -> str:
    """Перевести сообщение ядра или конвейера пакетов для английского UI."""
    if _LANG == "ru" or not message or _depth > 4:
        return message
    exact = _MESSAGES_EN.get(message)
    if exact is not None:
        return exact
    for pattern, template in _MESSAGE_PATTERNS_EN:
        match = pattern.search(message)
        if match is not None:
            groups = {
                key: kernel_message(value, _depth + 1)
                for key, value in match.groupdict().items()
                if value is not None
            }
            return template.format(**groups)
    for separator in ("; ", ", "):
        parts = message.split(separator)
        if len(parts) > 1:
            translated = [kernel_message(part, _depth + 1) for part in parts]
            if any(new != old for old, new in zip(parts, translated, strict=True)):
                return separator.join(translated)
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
    "реестр": "registry",
    "некорректные данные": "invalid data",
    "реестр: HKCU\\Software (код 5)": "registry: HKCU\\Software (code 5)",
    "ImmersiveColorSet разослан": "ImmersiveColorSet broadcast",
    "реестр AppEvents обновлён": "registry AppEvents updated",
    "у карточки нет ссылки на скачивание — применить нечего": (
        "This card has no download link — nothing to apply"
    ),
    "в пакете не нашлось ничего применимого для этой категории": (
        "Nothing applicable for this category was found in the package"
    ),
    "загрузка отменена пользователем": "download cancelled by the user",
    "SHA-256 не совпал с заявленным автором — файл отклонён": (
        "SHA-256 does not match the one declared by the author — the file was rejected"
    ),
    "архив превышает лимит распакованного размера — возможен zip-bomb": (
        "the archive exceeds the uncompressed size limit — a zip-bomb is possible"
    ),
    "в пакете есть только .ico без .ip: выбрать ярлык-цель за пользователя нельзя": (
        "the package only has .ico files without an .ip: a shortcut target cannot be guessed for the user"
    ),
    (
        "в пакете только .msstyles: стиль применится через хук темы Veneer — "
        "один раз установите хук (нужны права администратора) и перезагрузитесь "
        "(см. docs/THEMES.md)"
    ): (
        "the package only has .msstyles: the style applies through the Veneer theme hook — "
        "install the hook once (administrator rights are required) and reboot "
        "(see docs/THEMES.md)"
    ),
    "небезопасный путь": "unsafe path",
    "цель не .lnk": "target is not a .lnk",
    "ярлык-цель отсутствует в пакете": "the target shortcut is missing from the package",
    "файл иконки отсутствует в пакете": "the icon file is missing from the package",
}

#: Шаблонные переводы: (регулярка с именованными группами, шаблон .format).
_MESSAGE_PATTERNS_EN: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"^(?P<error>.+) \(откат выполнен, снапшот (?P<snapshot>[^)]+)\)$",
            re.DOTALL,
        ),
        "{error} (rollback performed, snapshot {snapshot})",
    ),
    (
        re.compile(
            r"^(?P<error>.+) \(изменения отменены снапшотом (?P<snapshot>[^)]+)\)$",
            re.DOTALL,
        ),
        "{error} (changes reverted using snapshot {snapshot})",
    ),
    (
        re.compile(r"^(?P<error>.+) \(откат выполнен\)$", re.DOTALL),
        "{error} (rollback performed)",
    ),
    (
        re.compile(r"^(?P<error>.+) \(ярлык восстановлен из снапшота\)$", re.DOTALL),
        "{error} (shortcut restored from snapshot)",
    ),
    (
        re.compile(
            r"^(?P<error>реестр|WinAPI): (?P<message>.+) \(код (?P<code>-?\d+)\)$",
            re.DOTALL,
        ),
        "{error}: {message} (code {code})",
    ),
    (
        re.compile(
            r"^сбой на шаге (?P<number>\d+) \((?P<step>[^)]*)\): (?P<error>.+); "
            r"выполнен автоматический откат$",
            re.DOTALL,
        ),
        "step {number} ({step}) failed: {error}; automatic rollback performed",
    ),
    (
        re.compile(r"^некорректные данные: (?P<message>.+)$", re.DOTALL),
        "invalid data: {message}",
    ),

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
    # ── Конвейер подготовки пакета (resolve/downloader/formats) ──────────────
    (
        re.compile(r"^для категории «(?P<category>[^»]+)» ещё нет парсера пакетов$", re.DOTALL),
        "there is no package parser for category “{category}” yet",
    ),
    (
        re.compile(r"^сеть недоступна: (?P<message>.+)$", re.DOTALL),
        "network unavailable: {message}",
    ),
    (
        re.compile(
            r"^в пакете не нашлось ничего применимого для этой категории\. (?P<hint>.+)$",
            re.DOTALL,
        ),
        "Nothing applicable for this category was found in the package. {hint}",
    ),
    (
        re.compile(r"^HTTP (?P<code>\d+) для (?P<url>.+)$", re.DOTALL),
        "HTTP {code} for {url}",
    ),
    (
        re.compile(
            r"^архив содержит (?P<count>\d+) записей \(лимит (?P<limit>\d+)\) — отклонён$",
            re.DOTALL,
        ),
        "the archive contains {count} entries (limit {limit}) — rejected",
    ),
    (
        re.compile(r"^zip-slip: подозрительный путь в архиве: (?P<name>.+)$", re.DOTALL),
        "zip-slip: suspicious path in the archive: {name}",
    ),
    (
        re.compile(r"^zip-slip: путь выходит за каталог: (?P<name>.+)$", re.DOTALL),
        "zip-slip: path escapes the target directory: {name}",
    ),
    (
        re.compile(
            r"^в архиве нет файлов для категории «(?P<category>[^»]+)» \(разрешены: (?P<allowed>.+)\)$",
            re.DOTALL,
        ),
        "the archive has no files for category “{category}” (allowed: {allowed})",
    ),
    (
        re.compile(
            r"^в \.inf роль (?P<role>\S+) ссылается на «(?P<ref>[^»]+)», но такого файла нет$",
            re.DOTALL,
        ),
        "the .inf role {role} refers to “{ref}”, but there is no such file",
    ),
    (
        re.compile(r"^в схеме \.inf не нашлись файлы для ролей: (?P<roles>.+)$", re.DOTALL),
        "the .inf scheme is missing files for roles: {roles}",
    ),
    (
        re.compile(r"^в \.inf указан «(?P<value>[^»]+)», но такого файла в пакете нет$", re.DOTALL),
        "the .inf mentions “{value}”, but there is no such file in the package",
    ),
    (
        re.compile(
            r"^для роли (?P<role>\S+) несколько файлов: «(?P<first>[^»]+)» и "
            r"«(?P<second>[^»]+)» — применён первый$",
            re.DOTALL,
        ),
        "several files for role {role}: “{first}” and “{second}” — the first one was applied",
    ),
    (
        re.compile(r"^имена файлов не распознаны \(нужен \.inf\): (?P<names>.+)$", re.DOTALL),
        "file names were not recognised (an .inf is needed): {names}",
    ),
    (
        re.compile(
            r"^в пакете несколько \.inf — использован «(?P<used>[^»]+)»; "
            r"другие варианты не применены: (?P<others>.+)$",
            re.DOTALL,
        ),
        "the package has several .inf files — “{used}” was used; "
        "the other variants were not applied: {others}",
    ),
    (
        re.compile(r"^роли не заданы \(Windows оставит свои\): (?P<roles>.+)$", re.DOTALL),
        "roles not specified (Windows will keep its own): {roles}",
    ),
    (
        re.compile(
            r"^(?P<reason>небезопасный путь|цель не \.lnk|ярлык-цель отсутствует в пакете|"
            r"файл иконки отсутствует в пакете): (?P<detail>.+)$",
            re.DOTALL,
        ),
        "{reason}: {detail}",
    ),
    (
        re.compile(
            r"^в «(?P<file>[^»]+)» пропущено записей: (?P<count>\d+) \((?P<details>.*)\)$",
            re.DOTALL,
        ),
        "entries skipped in “{file}”: {count} ({details})",
    ),
    (
        re.compile(
            r"^набор «(?P<file>[^»]+)» не содержит ни одного применимого ярлыка \.lnk — применять нечего$",
            re.DOTALL,
        ),
        "the set “{file}” has no applicable .lnk shortcut — nothing to apply",
    ),
    (
        re.compile(
            r"^для события (?P<event>\S+) несколько файлов: «(?P<first>[^»]+)» и "
            r"«(?P<second>[^»]+)» — применён первый$",
            re.DOTALL,
        ),
        "several files for event {event}: “{first}” and “{second}” — the first one was applied",
    ),
    (
        re.compile(r"^имена звуков не распознаны как системные события: (?P<names>.+)$", re.DOTALL),
        "sound names were not recognised as system events: {names}",
    ),
    (
        re.compile(
            r"^в пакете (?P<count>\d+) файлов \.theme — применён «(?P<name>[^»]+)» "
            r"\(первый по вложенности и алфавиту\)$",
            re.DOTALL,
        ),
        "the package has {count} .theme files — “{name}” was applied "
        "(first by nesting depth and alphabet)",
    ),
    (
        re.compile(
            r"^найден (?P<name>.+?) — это контейнер \.themepack, разбор не поддержан; "
            r"распакуйте его вручную и добавьте в каталог как набор файлов$",
            re.DOTALL,
        ),
        "found {name} — it is a .themepack container, which is not supported; "
        "unpack it manually and add it to the catalog as a set of files",
    ),
    (
        re.compile(
            r"^в пакете (?P<count>\d+) изображений — применено «(?P<name>[^»]+)» "
            r"\(выбрано по имени/размеру\)$",
            re.DOTALL,
        ),
        "the package has {count} images — “{name}” was applied (picked by name/size)",
    ),
    (
        re.compile(
            r"^формат «(?P<ext>[^»]+)» без чтения размера — выбрано по размеру файла$",
            re.DOTALL,
        ),
        "format “{ext}” without a readable size — picked by file size",
    ),
    (
        re.compile(
            r"^в пакете только \.msstyles: стиль применится через хук темы Veneer — "
            r"один раз установите хук \(нужны права администратора\) и перезагрузитесь "
            r"\(см\. docs/THEMES\.md\)$",
            re.DOTALL,
        ),
        "the package only has .msstyles: the style applies through the Veneer theme hook — "
        "install the hook once (administrator rights are required) and reboot "
        "(see docs/THEMES.md)",
    ),
]
