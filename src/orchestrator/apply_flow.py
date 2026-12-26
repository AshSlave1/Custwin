"""Оркестратор применения.

Цепочка (ТЗ): проверка совместимости → снапшот (внутри вызова ядра) → шаги
применения через ядро → запись в журнал. Откат — одним вызовом по snapshot_id.
Ядро само делает автооткат при сбое промежуточного шага (правило 2); оркестратор
дополнительно фиксирует всё в журнале и даёт UI отмену до критической точки.

Тестирование: ядро подменяется любым объектом с теми же методами (мок в pytest),
включая симуляцию сбоя на каждом шаге.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from assets import strings
from core import journal
from core import kernel as kernel_mod


class KernelLike(Protocol):
    """Контракт ядра глазами оркестратора (для моков в тестах)."""

    def check_compatibility(self, os_target: str, is_msstyles: bool) -> tuple[str, str]: ...
    def apply(self, category: str, **payload: Any) -> dict[str, Any]: ...
    def restore_snapshot(self, snapshot_id: str) -> dict[str, Any]: ...


class ResolvedLike(Protocol):
    """Что оркестратору нужно от разобранного пакета (packages.resolve.ResolvedPackage)."""

    @property
    def payload(self) -> dict[str, Any]: ...
    @property
    def warnings(self) -> list[str]: ...
    @property
    def is_msstyles(self) -> bool: ...


class FlowError(RuntimeError):
    """Применение не выполнено (запрет совместимости, сбой шага, отказ пользователя)."""

    def __init__(self, message: str, *, deny: bool = False) -> None:
        super().__init__(message)
        self.deny = deny  # True = жёсткий запрет (бейдж «новее системы» и т.п.)


@dataclass
class FlowResult:
    """Итог применения."""

    snapshot_id: str
    steps_done: list[str] = field(default_factory=list)
    verdict: str = "allow"
    verdict_message: str = ""
    auto_rolled_back: bool = False
    #: Предупреждения разбора пакета («часть записей пропущена» и т.п.) — показать в UI.
    warnings: list[str] = field(default_factory=list)


@dataclass
class ApplyFlow:
    """Один запуск применения карточки."""

    category: str
    title: str
    os_target: str
    payload: dict[str, Any]
    is_msstyles: bool = False
    #: Стадия 0: подготовка пакета (скачивание → распаковка → разбор → payload).
    #: None — payload уже готов (старый путь, тесты); тогда стадий три, а не четыре.
    resolver: Callable[[], ResolvedLike] | None = None
    #: Инъекция сбоя для тестов: номер стадии (0-based) в порядке выполнения.
    #: Без resolver: 0=совместимость, 1=применение, 2=журнал.
    #: С resolver:    0=подготовка, 1=совместимость, 2=применение, 3=журнал.
    inject_failure_at_step: int | None = None

    def run(
        self,
        kernel: KernelLike | None = None,
        *,
        confirm_warn: bool = False,
        progress: Any = None,
    ) -> FlowResult:
        """Выполнить применение.

        confirm_warn: пользователь подтвердил предупреждение (unknown/старее).
        progress: callback(step_name: str, index: int, total: int).
        """
        k: KernelLike = kernel or _RealKernel()
        payload = dict(self.payload)
        is_msstyles = self.is_msstyles
        warnings: list[str] = []

        total = 4 if self.resolver is not None else 3
        off = total - 3

        # 0) Подготовка пакета: скачивание/распаковка/разбор → реальный payload.
        if self.resolver is not None:
            _step(progress, strings.PIPELINE_PREPARE, 0, total)
            if self.inject_failure_at_step == 0:
                raise FlowError("симуляция сбоя на шаге подготовки пакета")
            resolved = self.resolver()
            payload = dict(resolved.payload)
            is_msstyles = is_msstyles or resolved.is_msstyles
            warnings = list(resolved.warnings)

        # 1) Совместимость — ДО любых изменений.
        verdict, message = k.check_compatibility(self.os_target, is_msstyles)
        if verdict == "deny":
            raise FlowError(message, deny=True)
        if verdict == "warn" and not confirm_warn:
            raise FlowError(message + strings.PIPELINE_CONFIRM_SUFFIX)

        _step(progress, strings.PIPELINE_COMPAT, off, total)

        # 2) Инъекция сбоя для тестов (в проде всегда None).
        if self.inject_failure_at_step == off:
            raise FlowError("симуляция сбоя на шаге совместимости")

        # 3) Применение (снапшот создаётся внутри ядра ДО изменений).
        _step(progress, strings.PIPELINE_APPLY, off + 1, total)
        if self.inject_failure_at_step == off + 1:
            raise FlowError("симуляция сбоя на шаге применения")
        if is_msstyles:
            # Служебный признак для ядра: ветка тем применит стиль через хук
            # темы (`apply_unsigned_msstyles`), а не файл .theme.
            payload["is_msstyles"] = True
        report = k.apply(self.category, **payload)

        # 4) Журнал + итог.
        _step(progress, strings.PIPELINE_JOURNAL, off + 2, total)
        snapshot_id = str(report.get("snapshot_id", ""))
        steps = [str(s) for s in report.get("steps_done", [])]
        journal.record_apply(self.category, self.title, snapshot_id, ok=True, details="; ".join(steps))
        if self.inject_failure_at_step == off + 2:
            # Сбой ПОСЛЕ применения: откат обязателен (тестовый сценарий).
            rollback(k, self.category, self.title, snapshot_id)
            raise FlowError("симуляция сбоя после применения — выполнен откат")

        return FlowResult(
            snapshot_id=snapshot_id,
            steps_done=steps,
            verdict=verdict,
            verdict_message=message,
            auto_rolled_back=bool(report.get("auto_rolled_back", False)),
            warnings=warnings,
        )


def rollback(
    kernel: KernelLike | None,
    category: str,
    title: str,
    snapshot_id: str,
) -> dict[str, Any]:
    """Откат по snapshot_id (один клик из UI)."""
    k: KernelLike = kernel or _RealKernel()
    if not snapshot_id:
        raise FlowError("нет snapshot_id — откат невозможен")
    report = k.restore_snapshot(snapshot_id)
    failures = report.get("failures", [])
    journal.record_rollback(
        category,
        title,
        snapshot_id,
        ok=not failures,
        details="; ".join(str(f) for f in failures),
    )
    return dict(report)


class _RealKernel:
    """Адаптер к реальному kernel.py (по умолчанию в проде)."""

    def check_compatibility(self, os_target: str, is_msstyles: bool) -> tuple[str, str]:
        return kernel_mod.check_compatibility(os_target, is_msstyles)

    def apply(self, category: str, **payload: Any) -> dict[str, Any]:
        return kernel_mod.apply(category, **payload)

    def restore_snapshot(self, snapshot_id: str) -> dict[str, Any]:
        return kernel_mod.restore_snapshot(snapshot_id)


def _step(progress: Any, name: str, i: int, total: int) -> None:
    if progress is not None:
        progress(name, i, total)
