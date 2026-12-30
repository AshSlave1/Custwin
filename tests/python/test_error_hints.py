"""Понятные ошибки: классификация отказов и подсказка «что сделать»."""
from __future__ import annotations

from assets import strings
from core import error_hints


def test_classify_network_admin_hook_compat() -> None:
    assert error_hints.classify("сеть недоступна: timeout") == "network"
    assert error_hints.classify("connection reset by peer") == "network"
    assert error_hints.classify("отказано в доступе") == "admin"
    assert error_hints.classify("Access is denied") == "admin"
    assert error_hints.classify("хук темы не установлен") == "hook"
    assert error_hints.classify(".msstyles требует хук") == "hook"
    assert error_hints.classify("пакет не совместим с Windows 11") == "compat"
    assert error_hints.classify("неизвестная беда") == "generic"
    assert error_hints.classify("что-то", deny=True) == "compat"


def test_hint_for_each_kind() -> None:
    assert error_hints.hint_for("timeout") == strings.ERRORS_HINT_NETWORK
    assert error_hints.hint_for("administrator required") == strings.ERRORS_HINT_ADMIN
    assert error_hints.hint_for("theme hook missing") == strings.ERRORS_HINT_HOOK
    assert error_hints.hint_for("Windows 11 not supported") == strings.ERRORS_HINT_COMPAT
    assert error_hints.hint_for("мусор") == strings.ERRORS_HINT_GENERIC


def test_with_hint_keeps_message_and_adds_docs_link() -> None:
    text = error_hints.with_hint("сеть недоступна")
    assert text.startswith("сеть недоступна")
    assert strings.ERRORS_HINT_NETWORK in text
    assert strings.ERRORS_DOCS_URL in text


def test_hook_docs_url_is_separate() -> None:
    assert error_hints.docs_url("hook") == strings.ERRORS_HOOK_DOCS_URL
    assert error_hints.docs_url("network") == strings.ERRORS_DOCS_URL


def test_classify_does_not_let_url_or_msstyles_hide_real_kind() -> None:
    # Ссылка в тексте — не сетевой отказ; решение ядра (deny) — всегда совместимость.
    assert error_hints.classify("не подходит: см. https://example.test/help") == "generic"
    assert error_hints.classify("HTTP 404 для https://example.test/a.zip") == "network"
    assert error_hints.classify(".msstyles не совместим с Windows 11") == "compat"
    assert error_hints.classify(".msstyles требует хук", deny=True) == "compat"
    # Хук с упоминанием администратора — всё ещё админская ошибка.
    assert error_hints.classify("хук темы: нужны права администратора") == "admin"
