"""Авто-парсер целевой версии Windows из текста (README, описание, название).

Regex по маркерам 1809/1903/1909/2004/20H2/21H1/21H2/22H2/23H2/24H2. Слова
«Windows 10/11» без конкретной версии дают "win10"/"win11". Ничего не найдено →
"unknown".

Семейства контента (OS_WIN10_ONLY / OS_WIN11_ONLY) нужны ядру для строгой
проверки: контент для чужого семейства — deny без исключений. friendly_os()
даёт человекочитаемую метку для бейджа карточки.
"""
from __future__ import annotations

import re

#: Порядок важен: сначала более специфичные маркеры.
_PATTERN = re.compile(
    r"\b(24H2|23H2|22H2|21H2|21H1|20H2|2004|1909|1903|1809)\b",
    re.IGNORECASE,
)

#: Слова-синонимы, которые НЕ являются версиями (защита от ложных срабатываний
#: на «Windows 10» / «10.0» — они не несут информации о release).
_NOISE = re.compile(r"\b(windows\s*1[01]|win\s*1[01]|win1[01]|10\.0)\b", re.IGNORECASE)

#: Семейство системы, когда конкретной версии в тексте нет.
_WIN11_RE = re.compile(r"\bwindows\s*11\b|\bwin\s*11\b|\bwin11\b|\bw11\b", re.IGNORECASE)
_WIN10_RE = re.compile(r"\bwindows\s*10\b|\bwin\s*10\b|\bwin10\b|\bw10\b", re.IGNORECASE)

#: Коды, подходящие ТОЛЬКО одному семейству Windows.
OS_WIN10_ONLY: frozenset[str] = frozenset(
    {"1809", "1903", "1909", "2004", "20H2", "21H1", "win10"}
)
OS_WIN11_ONLY: frozenset[str] = frozenset({"23H2", "24H2", "win11"})
#: Коды, подходящие обеим системам — за вердиктом идём в ядро.
OS_BOTH: frozenset[str] = frozenset({"21H2", "22H2"})


def parse_os_target(*texts: str) -> str:
    """Первый найденный маркер версии в любом из текстов, иначе семейство,
    иначе "unknown". Приоритет: название → описание → README."""
    for text in texts:
        if not text:
            continue
        cleaned = _NOISE.sub(" ", text)
        m = _PATTERN.search(cleaned)
        if m:
            return m.group(1).upper()
    for text in texts:  # версий нет — пробуем хотя бы семейство
        if not text:
            continue
        if _WIN11_RE.search(text):
            return "win11"
        if _WIN10_RE.search(text):
            return "win10"
    return "unknown"


def friendly_os(os_target: str) -> str:
    """Метка для бейджа карточки; "" — показать «версия не указана»."""
    if os_target in OS_WIN10_ONLY:
        return "Win 10"
    if os_target in OS_WIN11_ONLY:
        return "Win 11"
    if os_target in OS_BOTH:
        return os_target  # точная сборка; вердикт ядро решает отдельно
    return ""
