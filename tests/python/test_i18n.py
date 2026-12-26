"""Локализация интерфейса: полнота словаря, переключение и выбор языка.

Проверяем чистые данные и функции модуля `assets.strings` (без виджетов):
все русские константы имеют английский перевод, `set_language` обратима,
`resolve_language` уважает настройку и системную локаль.
"""
from __future__ import annotations

import pytest

from assets import strings
from core.config import resolve_language


def test_every_english_key_exists_in_russian_snapshot() -> None:
    ru_keys = set(strings._RU_SNAPSHOT)
    en_keys = set(strings._EN)
    assert en_keys - ru_keys == set(), "в _EN есть ключи, которых нет в русском снимке"
    assert ru_keys - en_keys == set(), "в русском снимке есть строки без английского перевода"


def test_english_dictionary_covers_all_tabs() -> None:
    assert set(strings._EN["TAB_NAMES"]) == set(strings._RU_SNAPSHOT["TAB_NAMES"])
    assert set(strings._EN["THEME_MODES"]) == set(strings._RU_SNAPSHOT["THEME_MODES"])
    assert set(strings._EN["PALETTES"]) == set(strings._RU_SNAPSHOT["PALETTES"])


@pytest.fixture(autouse=True)
def _restore_russian() -> None:
    yield
    strings.set_language("ru")


def test_set_language_en_translates_and_back() -> None:
    strings.set_language("en")
    assert strings.language() == "en"
    assert strings.CARD_APPLY == "Apply"
    assert strings.TAB_NAMES["themes"] == "Themes"
    assert "Windows 10" in strings.APP_TITLE

    strings.set_language("ru")
    assert strings.language() == "ru"
    assert strings.CARD_APPLY == "Применить"
    assert strings.TAB_NAMES["themes"] == "Темы"


def test_set_language_unknown_falls_back_to_russian() -> None:
    strings.set_language("en")
    strings.set_language("klingon")
    assert strings.language() == "ru"
    assert strings.CARD_APPLY == "Применить"


def test_tab_names_cover_categories_and_snapshots() -> None:
    from catalog.models import CATEGORIES

    assert set(CATEGORIES) | {"snapshots"} == set(strings.TAB_NAMES)


@pytest.mark.parametrize(
    ("setting", "locale", "expected"),
    [
        ("ru", "en_US", "ru"),
        ("en", "ru_RU", "en"),
        ("system", "ru_RU", "ru"),
        ("system", "ru-RU", "ru"),
        ("system", "en_US", "en"),
        ("system", "de_DE", "en"),
        ("system", "", "en"),
        ("garbage", "ru_RU", "ru"),
    ],
)
def test_resolve_language(setting: str, locale: str, expected: str) -> None:
    assert resolve_language(setting, locale) == expected


def test_kernel_message_translates_exact_and_templates() -> None:
    strings.set_language("en")
    assert strings.kernel_message("Акцентный цвет применён.") == "Accent colour applied."
    msg = strings.kernel_message(
        "Пакет создан для Windows 22H2 (build 22621), ваша система — build 19045. "
        "Контент НОВЕЕ системы: применение запрещено."
    )
    assert "22H2" in msg and "22621" in msg and "19045" in msg
    assert "not allowed" in msg
    assert "DPI = 125%" in strings.kernel_message(
        "DPI = 125%: проверьте чёткость стиля после применения."
    )


def test_kernel_message_keeps_unknown_text() -> None:
    strings.set_language("en")
    assert strings.kernel_message("совсем незнакомый текст") == "совсем незнакомый текст"
    strings.set_language("ru")
    assert strings.kernel_message("Акцентный цвет применён.") == "Акцентный цвет применён."
