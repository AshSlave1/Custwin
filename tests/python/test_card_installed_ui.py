"""Карточка и состояние «установлено»: без моего глаза не останется.

Проверяем на живом Qt (offscreen): запись apply в журнале включает бейдж
и кнопку «Снять» только у той карточки, которая стоит в системе; откат
по snapshot_id снимает её с «установлено».
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from assets import strings
from catalog.models import CatalogItem
from core import journal


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _item(title: str, category: str = "cursors") -> CatalogItem:
    return CatalogItem(
        title=title,
        category=category,
        source_url=f"https://example.test/{title}",
        download_url="https://example.test/pkg.zip",
        source="github",
    )


def test_installed_card_shows_badge_and_remove_button(qapp: QApplication) -> None:
    from ui import card as card_mod

    journal.record_apply("cursors", "BlueArchive", "s-1", ok=True)
    widget = card_mod.CardWidget(_item("BlueArchive"))
    assert widget.installed_entry() is not None
    assert not widget._installed_badge.isHidden()
    assert not widget._remove_btn.isHidden()
    assert widget._apply_btn.isHidden()
    assert widget._remove_btn.text() == strings.CARD_REMOVE


def test_other_card_is_not_installed(qapp: QApplication) -> None:
    from ui import card as card_mod

    journal.record_apply("cursors", "BlueArchive", "s-1", ok=True)
    widget = card_mod.CardWidget(_item("OtherCursor"))
    assert widget.installed_entry() is None
    assert widget._remove_btn.isHidden()
    assert not widget._apply_btn.isHidden()


def test_rollback_clears_installed_state_on_card(qapp: QApplication) -> None:
    from ui import card as card_mod

    journal.record_apply("cursors", "BlueArchive", "s-1", ok=True)
    journal.record_rollback("cursors", "BlueArchive", "s-1", ok=True)
    widget = card_mod.CardWidget(_item("BlueArchive"))
    assert widget.installed_entry() is None
    assert widget._remove_btn.isHidden()


def test_set_removing_disables_remove_button(qapp: QApplication) -> None:
    from ui import card as card_mod

    journal.record_apply("cursors", "BlueArchive", "s-1", ok=True)
    widget = card_mod.CardWidget(_item("BlueArchive"))
    widget.set_removing(True)
    assert not widget._remove_btn.isEnabled()
    widget.set_removing(False)
    assert widget._remove_btn.isEnabled()
