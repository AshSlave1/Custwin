"""Обёртка Rust-ядра (PyO3-модуль `veneer_core`).

Правило архитектуры: это ЕДИНСТВЕННАЯ точка, где Python касается системных
операций — и то делегированием в ядро. В остальном Python-коде НЕТ ни ctypes,
ни winreg (проверяется в финальном QA grep'ом).

Правило 7 (честная деградация): если wheel ядра не собран/не установлен,
оболочка запускается, каталог/краулеры/UI работают, а системные операции
честно помечаются «ядро недоступно» вместо имитации.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from assets import strings

log = logging.getLogger(__name__)


class KernelUnavailable(RuntimeError):
    """Ядро не собрано/не установлено — системные операции недоступны (честно)."""


class CompatDenied(RuntimeError):
    """Применение запрещено проверкой совместимости (контент новее системы и т.п.)."""


try:  # PyO3-модуль, собранный через `maturin develop` / wheel
    import veneer_core as _core

    KERNEL_AVAILABLE = True
except ImportError:  # дев-режим без собранного ядра
    _core = None
    KERNEL_AVAILABLE = False
    log.warning("veneer_core не импортирован: системные операции будут недоступны")


@dataclass(frozen=True)
class SystemInfo:
    """Отчёт о системе из ядра (зеркало rust compat::SystemInfo)."""

    build: int
    ubr: int | None
    display_version: str | None
    is_64bit: bool
    dpi_percent: int
    apps_use_light_theme: bool
    system_uses_light_theme: bool
    is_windows_11: bool


def _require() -> Any:
    if _core is None:
        raise KernelUnavailable(
            strings.kernel_message(
                "Rust-ядро (veneer_core) не собрано. Выполните `maturin develop` в папке core/ "
                "(см. README.md, раздел «Сборка за 5 команд»)."
            )
        )
    return _core


def ping() -> str:
    """Проверка связи с ядром (этап 1 каркаса)."""
    return str(_require().ping())


def get_system_info() -> SystemInfo:
    """RtlGetVersion + UBR + DPI + режимы темы."""
    d = _require().get_system_info()
    return SystemInfo(**d)


# Вердикт зависит только от неизменных за время работы параметров системы
# (build / DPI / Win11) и os_target, поэтому кэшируется: карточки спрашивают
# его сотнями из главного потока UI, а вызов ядра должен быть мгновенным.
_VERDICTS: dict[tuple[str, bool], tuple[str, str]] = {}


def check_compatibility(os_target: str, is_msstyles: bool = False) -> tuple[str, str]:
    """Вердикт совместимости: ("allow"|"warn"|"deny", сообщение).

    Если ядро недоступно — честный "warn" вместо ложного "allow":
    применять без проверки совместимости нельзя.
    """
    if _core is None:
        return ("warn", strings.KERNEL_DOWN_COMPAT)
    key = (os_target, is_msstyles)
    cached = _VERDICTS.get(key)
    if cached is not None:
        return cached
    try:
        verdict: tuple[str, str] = _core.check_compatibility(os_target, is_msstyles)
    except _core.CoreCompatError as e:
        verdict = ("deny", strings.kernel_message(str(e)))
    verdict = (verdict[0], strings.kernel_message(verdict[1]))
    _VERDICTS[key] = verdict
    return verdict


def restore_snapshot(snapshot_id: str) -> dict[str, Any]:
    """Откат изменения по id снапшота."""
    return dict(_require().restore_snapshot(snapshot_id))


#: Семейство текущей ОС для сортировки по совместимости ("win10" | "win11").
def os_family() -> str:
    """Текущее семейство Windows; без ядра — честный дефолт `win10`."""
    if _core is None:
        return "win10"
    try:
        return "win11" if get_system_info().is_windows_11 else "win10"
    except Exception:
        return "win10"


def list_snapshots() -> list[dict[str, Any]]:
    """Все снапшоты (новые первыми)."""
    return [dict(d) for d in _require().list_snapshots()]


def plan_taskbar_tweak(name: str, value: int) -> dict[str, Any]:
    """Построить dry-run отчёт для твика панели задач без изменения системы."""
    return dict(_require().plan_taskbar_tweak(name, value))


#: Режимы применения, которые понимает ядро.
TARGETS: frozenset[str] = frozenset({"live", "sandbox", "dry_run"})


def _target(target: str) -> str:
    """Проверить режим до вызова ядра: опечатка не должна дойти до WinAPI."""
    if target not in TARGETS:
        raise ValueError(
            strings.kernel_message(
                f"неизвестный режим применения: {target}; допустимы live, sandbox, dry_run"
            )
        )
    return target


def apply(
    category: str,
    target: str = "live",
    **payload: Any,
) -> dict[str, Any]:
    """Единая точка применения: маршрутизация по категории в функции ядра.

    `target` — режим: `live` (по умолчанию, меняет профиль пользователя),
    `sandbox` (изолированные копии в HKCU\\Software\\Veneer\\Sandbox и рабочей
    папке) или `dry_run` (только план, система не читается и не меняется).

    Все живые вызовы уже снимают снапшот внутри ядра (правило 2) и делают
    автооткат при сбое промежуточного шага.
    """
    k = _require()
    mode = _target(target)
    if category == "cursors":
        return dict(k.apply_cursor_scheme(payload["name"], payload["entries"], mode))
    if category == "sounds":
        return dict(k.apply_sound_scheme(payload["name"], payload["entries"], mode))
    if category == "wallpaper":
        return dict(
            k.apply_wallpaper(payload["path"], payload.get("style", "fill"), mode)
        )
    if category == "accents":
        return dict(
            k.apply_accent(
                payload["hex"],
                payload.get("on_taskbar", True),
                payload.get("on_titlebars", False),
                mode,
            )
        )
    if category == "taskbar":
        return dict(
            k.apply_taskbar_tweak(payload["name"], int(payload["value"]), mode)
        )
    if category == "icons":
        if "path" in payload:
            return dict(k.apply_icon_pack(payload["path"], mode))
        return dict(
            k.set_lnk_icon(
                payload["lnk"], payload["icon"], int(payload.get("index", 0)), mode
            )
        )
    if category == "themes":
        if payload.get("is_msstyles"):
            return dict(k.apply_unsigned_msstyles(payload["path"], 0, 0, mode))
        return dict(k.apply_theme_file(payload["path"], mode))
    raise ValueError(
        strings.kernel_message(f"неизвестная категория применения: {category}")
    )


def install_theme_files(theme_dir: str, target: str = "live") -> dict[str, Any]:
    """Установить файлы темы из каталога (в песочницу — без прав администратора)."""
    return dict(_require().install_theme_files(theme_dir, _target(target)))


def get_theme_hook_status() -> dict[str, Any]:
    """Состояние хука темы (файлы DLL, IFEO, прокси-ключи, загруженность).

    Ключи: loaded, dll_installed, dll_paths, ifeo_configured, verifier_dlls,
    foreign_verifiers, proxy_keys_configured, proxy_keys_total, ready, summary.
    """
    return dict(_require().get_theme_hook_status())


def install_theme_hook(source_dir: str | None = None, replace_foreign: bool = False) -> dict[str, Any]:
    """Установить хук темы: DLL в System32/SysWOW64, IFEO winlogon, прокси-ключи.

    Нужны права администратора. Любой сбой откатывает изменения по снапшоту.
    replace_foreign=True заменяет чужой VerifierDlls (например, апстрим
    SecureUxTheme) нашим хуком — в системе остаётся ровно один хук темы.
    """
    return dict(_require().install_theme_hook(source_dir, replace_foreign))


def uninstall_theme_hook(install_snapshot: str) -> dict[str, Any]:
    """Снять хук темы по снапшоту, снятому при установке (snapshot_id из install)."""
    return dict(_require().uninstall_theme_hook(install_snapshot))
