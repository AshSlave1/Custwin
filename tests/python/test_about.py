"""Экран «О программе»: ссылки и честные упоминания лицензий.

Виджеты не создаём (pytest без QApplication): проверяем чистые данные —
адреса ссылок ведут в публичный репозиторий и на реальные файлы лицензий,
а тексты называют обе лицензии и хук темы.
"""
from __future__ import annotations

from assets import strings
from ui import about_dialog


def test_about_links_point_at_repo_and_license_files() -> None:
    links = dict(about_dialog.about_links())
    assert links[strings.ABOUT_OPEN_REPO] == about_dialog.REPO_URL
    assert links[strings.ABOUT_OPEN_LICENSE_MIT].endswith("/blob/main/LICENSE")
    assert links[strings.ABOUT_OPEN_LICENSE_LGPL].endswith("/blob/main/native/COPYING.LGPL-2.1")
    assert links[strings.ABOUT_OPEN_NATIVE].endswith("/tree/main/native")
    assert all(url.startswith("https://") for url in links.values())


def test_about_license_items_name_both_licenses_and_hook() -> None:
    text = "\n".join(about_dialog._license_items())
    assert "MIT" in text
    assert "LGPL-2.1" in text
    assert "SecureUxTheme" in text
    assert "VeneerThemeHook.dll" in text
    assert "native/" in text


def test_version_string_is_clean() -> None:
    assert strings.APP_VERSION
    assert strings.APP_VERSION.count(".") == 2
    assert not strings.APP_VERSION.startswith("v")
