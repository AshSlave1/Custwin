"""Строковые ресурсы интерфейса (русский). Правило: никаких литералов строк
в виджетах — только отсюда. Это упрощает будущую локализацию и вычитку текста.
"""
from __future__ import annotations

APP_TITLE = "CustMgr — менеджер кастомизации Windows 10"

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

THEME_MODES: dict[str, str] = {
    "light": "Светлая",
    "dark": "Тёмная",
    "system": "Как в системе",
}

CARD_APPLY = "Применить"
CARD_NO_PACKAGE = "Ссылка на пакет не найдена — применять нечего"
CARD_AUTHOR = "Автор"
CARD_SOURCE = "Источник"
CARD_RATING = "Рейтинг"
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

DENY_TITLE = "Применение запрещено"
WIN11_MESSAGE = "Обнаружена Windows 11. CustMgr поддерживает только Windows 10."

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

EXPERIMENTAL_TITLE = "Экспериментальный режим"
EXPERIMENTAL_WARN = (
    "Замена системных DLL (imageres.dll) затрагивает защищённые файлы Windows (WRP).\n"
    "Будут выполнены: бэкап оригинала + точка восстановления.\n"
    "Подтвердите дважды, что понимаете риск."
)
EXPERIMENTAL_CONFIRM_1 = "Я понимаю риск"
EXPERIMENTAL_CONFIRM_2 = "Подтверждаю повторно: заменить"

SOURCE_UNAVAILABLE_NOTE = "Источник недоступен из вашей сети — пропущен (обход блокировок запрещён)."
