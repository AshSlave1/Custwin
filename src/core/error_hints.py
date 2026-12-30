"""Понятные ошибки: к сообщению добавляются причина/подсказка и ссылка на доки.

Классификация намеренно грубая и по ключевым словам: ядро и загрузчик пишут
тексты по-разному, а пользователю нужен короткий следующий шаг, а не стек.
Неизвестное сообщение не теряется — к нему добавляется общая подсказка.
"""
from __future__ import annotations

import re

from assets import strings

_NETWORK_MARKERS = (
    "сеть",
    "network",
    "timeout",
    "timed out",
    "connection",
    "соединен",
    "не удалось скачать",
    "dns",
    "10060",
)
#: Ответы HTTP с кодом ошибки — сетевой отказ; ссылки в тексте (https://…)
#: к сети отношения не имеют и не должны перебивать остальные категории.
_HTTP_ERROR_RE = re.compile(r"\bhttp\s+[45]\d\d\b")
_ADMIN_MARKERS = (
    "администратор",
    "administrator",
    "elevat",
    "access is denied",
    "отказано в доступе",
    "winerror 5",
)
_HOOK_MARKERS = (
    "хук",
    "hook",
    ".msstyles",
    "theme hook",
)
_COMPAT_MARKERS = (
    "не совместим",
    "not compatible",
    "windows 11",
    "новее",
    "newer",
    "unsupported",
    "не поддерживается",
)


def classify(message: str, *, deny: bool = False) -> str:
    """Категория отказа: network | admin | hook | compat | generic.

    Явный отказ ядра (deny) — всегда compat: иначе сообщение вида «.msstyles не
    совместим с Windows 11» уходило бы в подсказку про хук, что пользователя
    только запутает. Явные маркеры совместимости проверяются раньше «хука», а
    «хук» с упоминанием администратора — остаётся админской ошибкой.
    """
    text = message.casefold()
    if deny:
        return "compat"
    if any(m in text for m in _NETWORK_MARKERS) or _HTTP_ERROR_RE.search(text):
        return "network"
    if any(m in text for m in _ADMIN_MARKERS):
        return "admin"
    if any(m in text for m in _COMPAT_MARKERS):
        return "compat"
    if any(m in text for m in _HOOK_MARKERS):
        return "hook"
    return "generic"


def hint_for(message: str, *, deny: bool = False) -> str:
    """Короткая подсказка «что сделать» под сообщением об ошибке."""
    kind = classify(message, deny=deny)
    if kind == "network":
        return strings.ERRORS_HINT_NETWORK
    if kind == "admin":
        return strings.ERRORS_HINT_ADMIN
    if kind == "hook":
        return strings.ERRORS_HINT_HOOK
    if kind == "compat":
        return strings.ERRORS_HINT_COMPAT
    return strings.ERRORS_HINT_GENERIC


def docs_url(kind: str) -> str:
    """Ссылка на раздел документации для категории ошибки."""
    if kind == "hook":
        return strings.ERRORS_HOOK_DOCS_URL
    return strings.ERRORS_DOCS_URL


def with_hint(message: str, *, deny: bool = False) -> str:
    """Сообщение + подсказка + ссылка на доки (для UI и статусбара)."""
    kind = classify(message, deny=deny)
    hint = hint_for(message, deny=deny)
    url = docs_url(kind)
    return f"{message}\n\n{hint}\n{strings.ERRORS_DOCS_HINT.format(url=url)}"
