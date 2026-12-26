"""Авто-парсер целевой версии Windows."""
from __future__ import annotations

from catalog.os_target import parse_os_target


def test_known_versions() -> None:
    assert parse_os_target("Fluent theme for 22H2") == "22H2"
    assert parse_os_target("old pack", "works on 2004 and later") == "2004"
    assert parse_os_target("21H1 cursors") == "21H1"
    assert parse_os_target("legacy 1903 build") == "1903"


def test_case_insensitive() -> None:
    assert parse_os_target("for windows 22h2 users") == "22H2"


def test_unknown_when_nothing_found() -> None:
    assert parse_os_target("Beautiful dark theme") == "unknown"
    assert parse_os_target("") == "unknown"
    assert parse_os_target(None or "") == "unknown"


def test_family_fallback_when_no_release_found() -> None:
    # «Windows 10/11» без точного release → семейство; вердикт решает ядро.
    assert parse_os_target("Best Windows 10 theme") == "win10"
    assert parse_os_target("Cool Windows 11 pack") == "win11"
    assert parse_os_target("Best Windows 10 theme") != "22H2"


def test_priority_first_text_wins() -> None:
    assert parse_os_target("for 21H2", "also 22H2") == "21H2"
