"""Звуки: каждый .wav → событие из SOUND_EVENTS ядра.

Имена в пакетах бывают какими угодно («Windows Start.wav», «windows_start.wav»,
«start.wav», «Logon.wav»), поэтому сопоставление идёт через нормализацию имени
(только a-z0-9) и таблицу алиасов. Нераспознанный .wav в warnings, а не в тишину.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from catalog.models import CatalogItem

#: События — строго как в ядре (core/src/applier/sounds.rs::SOUND_EVENTS).
SOUND_EVENTS: tuple[str, ...] = (
    "SystemAsterisk", "SystemExclamation", "SystemExit", "SystemHand",
    "SystemNotification", "SystemQuestion", "SystemStart", "SystemStartMenu",
    "WindowsLogon", "WindowsLogoff", "WindowsUnlock", "WindowsLock",
    "ChangeTheme", "MailBeep",
)

#: Алиасы по нормализованному имени файла (без расширения).
NAME_ALIASES: dict[str, str] = {
    # SystemStart
    "start": "SystemStart", "windowsstart": "SystemStart", "startup": "SystemStart",
    "windowsstartup": "SystemStart",
    # SystemStartMenu
    "startmenu": "SystemStartMenu", "menustart": "SystemStartMenu",
    "menupopup": "SystemStartMenu", "windowsstartmenu": "SystemStartMenu",
    # WindowsLogon / Logoff
    "logon": "WindowsLogon", "windowslogon": "WindowsLogon", "login": "WindowsLogon",
    "logoff": "WindowsLogoff", "windowslogoff": "WindowsLogoff", "logout": "WindowsLogoff",
    # Lock / Unlock
    "lock": "WindowsLock", "windowslock": "WindowsLock",
    "unlock": "WindowsUnlock", "windowsunlock": "WindowsUnlock",
    # SystemAsterisk
    "asterisk": "SystemAsterisk", "info": "SystemAsterisk", "information": "SystemAsterisk",
    "windowsinfo": "SystemAsterisk",
    # SystemExclamation
    "exclamation": "SystemExclamation", "warning": "SystemExclamation",
    "windowswarning": "SystemExclamation", "warn": "SystemExclamation",
    # SystemQuestion
    "question": "SystemQuestion", "windowsquestion": "SystemQuestion",
    "ask": "SystemQuestion",
    # SystemHand
    "systemhand": "SystemHand", "criticalstop": "SystemHand", "critical": "SystemHand",
    "error": "SystemHand", "windserror": "SystemHand", "windowserror": "SystemHand",
    "stop": "SystemHand", "hand": "SystemHand",
    # SystemNotification
    "notification": "SystemNotification", "notify": "SystemNotification",
    "systemnotification": "SystemNotification", "balloon": "SystemNotification",
    # SystemExit
    "exit": "SystemExit", "shutdown": "SystemExit", "windowsshutdown": "SystemExit",
    # ChangeTheme
    "changetheme": "ChangeTheme", "themechange": "ChangeTheme", "theme": "ChangeTheme",
    # MailBeep
    "mailbeep": "MailBeep", "mail": "MailBeep", "newmail": "MailBeep",
}

_EVENT_BY_LOWER = {e.lower(): e for e in SOUND_EVENTS}


def normalize(text: str) -> str:
    """Имя → только строчные латинские буквы и цифры."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def event_for_stem(stem: str) -> str | None:
    """Событие по имени файла: точное, без хвостовых цифр, или по словам."""
    whole = normalize(stem)
    if whole in NAME_ALIASES:
        return NAME_ALIASES[whole]
    if whole.lower() in _EVENT_BY_LOWER:
        return _EVENT_BY_LOWER[whole.lower()]
    trimmed = whole.rstrip("0123456789")
    if trimmed in NAME_ALIASES:
        return NAME_ALIASES[trimmed]
    words = [w for w in re.split(r"[^a-z0-9]+", stem.lower()) if w]
    # Длинные имена вроде «Windows Start Menu» — сначала пробуем словосочетание.
    for n in range(len(words), 0, -1):
        for i in range(0, len(words) - n + 1):
            chunk = "".join(words[i : i + n])
            if chunk in NAME_ALIASES:
                return NAME_ALIASES[chunk]
            if chunk in _EVENT_BY_LOWER:
                return _EVENT_BY_LOWER[chunk]
    return None


def build(source_dir: Path, files: list[Path], item: CatalogItem) -> tuple[dict[str, Any], list[str]]:
    """Собрать звуковую схему из распакованного пакета."""
    warnings: list[str] = []
    chosen: dict[str, Path] = {}
    unrecognized: list[str] = []

    wavs = sorted(
        (f for f in files if f.suffix.lower() == ".wav"),
        key=lambda p: p.name.lower(),
    )
    for f in wavs:
        event = event_for_stem(f.stem)
        if event is None:
            unrecognized.append(f.name)
            continue
        if event in chosen:
            warnings.append(
                f"для события {event} несколько файлов: «{chosen[event].name}» и «{f.name}» — применён первый"
            )
            continue
        chosen[event] = f

    if unrecognized:
        tail = "…" if len(unrecognized) > 8 else ""
        warnings.append(
            "имена звуков не распознаны как системные события: "
            + ", ".join(unrecognized[:8]) + tail
        )

    if not chosen:
        return ({}, warnings)

    entries = [(event, str(chosen[event])) for event in SOUND_EVENTS if event in chosen]
    payload = {"name": item.title, "entries": entries}
    return (payload, warnings)
