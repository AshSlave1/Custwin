"""Оркестратор на моке FFI: применение, запрет «новее системы», подтверждение
предупреждений и симуляция сбоя на КАЖДОМ шаге с обязательным откатом."""
from __future__ import annotations

from typing import Any

import pytest

from orchestrator.apply_flow import ApplyFlow, FlowError, rollback


class FakeKernel:
    """Мок ядра: те же методы, что у kernel.py, без Rust."""

    def __init__(self, verdict: tuple[str, str] = ("allow", "")) -> None:
        self.verdict = verdict
        self.applied: list[dict[str, Any]] = []
        self.restored: list[str] = []

    def check_compatibility(self, os_target: str, is_msstyles: bool) -> tuple[str, str]:
        return self.verdict

    def apply(self, category: str, **payload: Any) -> dict[str, Any]:
        self.applied.append({"category": category, "payload": payload})
        return {
            "snapshot_id": "snap-1",
            "steps_done": ["файлы", "реестр", "broadcast"],
            "auto_rolled_back": False,
        }

    def restore_snapshot(self, snapshot_id: str) -> dict[str, Any]:
        self.restored.append(snapshot_id)
        return {"restored": 3, "failures": []}


def _flow(**kw: Any) -> ApplyFlow:
    base: dict[str, Any] = dict(
        category="cursors", title="Test", os_target="22H2", payload={"name": "T", "entries": []}
    )
    base.update(kw)
    return ApplyFlow(**base)


def test_happy_path() -> None:
    k = FakeKernel()
    res = _flow().run(k)
    assert res.snapshot_id == "snap-1"
    assert len(k.applied) == 1
    assert res.verdict == "allow"


def test_deny_newer_than_system() -> None:
    k = FakeKernel(verdict=("deny", "контент новее системы"))
    with pytest.raises(FlowError) as ei:
        _flow().run(k)
    assert ei.value.deny is True
    assert k.applied == []  # ничего не применялось


def test_warn_requires_confirm() -> None:
    k = FakeKernel(verdict=("warn", "unknown target"))
    with pytest.raises(FlowError):
        _flow().run(k, confirm_warn=False)
    assert k.applied == []
    res = _flow().run(k, confirm_warn=True)  # с подтверждением — проходит
    assert res.snapshot_id == "snap-1"


@pytest.mark.parametrize("step", [0, 1, 2])
def test_failure_at_every_step(step: int) -> None:
    """Симуляция сбоя на каждом шаге: применение не остаётся «полуприменённым».

    Шаг 2 — сбой ПОСЛЕ записи ядра: оркестратор обязан откатить по snapshot_id.
    """
    k = FakeKernel()
    flow = _flow(inject_failure_at_step=step)
    with pytest.raises(FlowError):
        flow.run(k)
    if step == 2:
        assert k.restored == ["snap-1"], "после сбоя пост-применения обязателен откат"
    else:
        assert k.applied == [], "до шага применения реестр не трогается"


class FakePackage:
    """Мок ResolvedPackage: только то, что читает оркестратор."""

    def __init__(
        self,
        payload: dict[str, Any] | None = None,
        warnings: list[str] | None = None,
        is_msstyles: bool = False,
    ) -> None:
        self.payload = payload if payload is not None else {"name": "T", "entries": [("Arrow", "a.cur")]}
        self.warnings = warnings or []
        self.is_msstyles = is_msstyles


def test_resolver_feeds_real_payload_and_warnings() -> None:
    k = FakeKernel()
    calls: list[int] = []

    def resolver() -> FakePackage:
        calls.append(1)
        return FakePackage(warnings=["часть записей пропущена"])

    res = _flow(payload={}, resolver=resolver).run(k)
    assert calls == [1]
    assert k.applied[0]["payload"] == {"name": "T", "entries": [("Arrow", "a.cur")]}
    assert res.warnings == ["часть записей пропущена"]


def test_resolver_msstyles_reaches_compatibility_check() -> None:
    class StrictKernel(FakeKernel):
        def __init__(self) -> None:
            super().__init__()
            self.seen_msstyles: list[bool] = []

        def check_compatibility(self, os_target: str, is_msstyles: bool) -> tuple[str, str]:
            self.seen_msstyles.append(is_msstyles)
            return ("deny", "сторонние .msstyles запрещены")

    k = StrictKernel()
    with pytest.raises(FlowError) as ei:
        _flow(payload={}, resolver=lambda: FakePackage(is_msstyles=True)).run(k)
    assert ei.value.deny is True
    assert k.seen_msstyles == [True]
    assert k.applied == []


def test_resolver_error_prevents_apply() -> None:
    k = FakeKernel()

    def resolver() -> FakePackage:
        raise RuntimeError("в пакете не нашлось ничего применимого")

    with pytest.raises(RuntimeError, match="ничего применимого"):
        _flow(payload={}, resolver=resolver).run(k)
    assert k.applied == []


@pytest.mark.parametrize("step", [0, 1, 2, 3])
def test_failure_at_every_stage_with_resolver(step: int) -> None:
    k = FakeKernel()
    flow = _flow(payload={}, resolver=lambda: FakePackage(), inject_failure_at_step=step)
    with pytest.raises(FlowError):
        flow.run(k)
    if step == 3:
        assert k.restored == ["snap-1"]
    elif step == 2:
        # сбой применён, но без отката (инъекция ДО k.apply) — реестр не тронут
        assert k.applied == []
    else:
        assert k.applied == []


def test_progress_reports_four_stages_with_resolver() -> None:
    seen: list[tuple[str, int, int]] = []
    _flow(payload={}, resolver=lambda: FakePackage()).run(
        FakeKernel(), progress=lambda name, i, total: seen.append((name, i, total))
    )
    assert [i for _, i, _ in seen] == [0, 1, 2, 3]
    assert all(total == 4 for _, _, total in seen)
    assert "Подготовка" in seen[0][0]


def test_rollback_helper() -> None:
    k = FakeKernel()
    report = rollback(k, "cursors", "Test", "snap-9")
    assert report["restored"] == 3
    assert k.restored == ["snap-9"]


def test_rollback_without_snapshot_id_is_error() -> None:
    with pytest.raises(FlowError):
        rollback(FakeKernel(), "cursors", "Test", "")
