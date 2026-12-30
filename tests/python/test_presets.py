"""Пресеты-композиции: хранилище JSON, сборка из журнала, импорт/экспорт,
применение через `ApplyFlow` и автоматический откат при сбое."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import presets
from catalog.models import CatalogItem
from core import journal


def _item(title: str, category: str = "themes", **kw: Any) -> CatalogItem:
    return CatalogItem(
        title=title,
        category=category,
        source_url=f"https://example.org/{title}",
        download_url=f"https://example.org/{title}.zip",
        **kw,
    )


class FakeResolved:
    def __init__(self, payload: dict[str, Any] | None = None) -> None:
        self.payload = payload or {"name": "T", "entries": []}
        self.warnings: list[str] = []
        self.is_msstyles = False


class FakeKernel:
    def __init__(self, fail_on: int | None = None) -> None:
        self.fail_on = fail_on
        self.applied: list[dict[str, Any]] = []
        self.restored: list[str] = []
        self._n = 0

    def check_compatibility(self, os_target: str, is_msstyles: bool) -> tuple[str, str]:
        return ("allow", "")

    def apply(self, category: str, **payload: Any) -> dict[str, Any]:
        self._n += 1
        if self.fail_on is not None and self._n == self.fail_on:
            raise RuntimeError("boom")
        self.applied.append({"category": category, "payload": payload})
        return {
            "snapshot_id": f"snap-{self._n}",
            "steps_done": ["ok"],
            "auto_rolled_back": False,
        }

    def restore_snapshot(self, snapshot_id: str) -> dict[str, Any]:
        self.restored.append(snapshot_id)
        return {"restored": 1, "failures": []}


def test_preset_json_roundtrip_and_upsert(tmp_path: Path) -> None:
    preset = presets.Preset(id="p-1", name="Мой", items=[_item("T1"), _item("C1", "cursors")])
    presets.upsert_preset(preset)
    loaded = presets.load_presets()
    assert [p.name for p in loaded] == ["Мой"]
    assert [(i.category, i.title) for i in loaded[0].items] == [
        ("themes", "T1"),
        ("cursors", "C1"),
    ]
    preset.name = "Новое имя"
    presets.upsert_preset(preset)
    assert [p.name for p in presets.load_presets()] == ["Новое имя"]
    presets.delete_preset("p-1")
    assert presets.load_presets() == []


def test_preset_from_dict_tolerates_minimal_entries() -> None:
    preset = presets.Preset.from_dict(
        {
            "name": "Мини",
            "items": [
                {"title": "Only title", "category": "sounds"},
                {"title": "Bad category", "category": "nope"},
                "not a dict",
            ],
        }
    )
    assert [i.title for i in preset.items] == ["Only title"]
    assert preset.items[0].source_url == ""


def test_preset_from_dict_rejects_broken() -> None:
    with pytest.raises(ValueError):
        presets.Preset.from_dict({"name": "", "items": []})
    with pytest.raises(ValueError):
        presets.Preset.from_dict({"name": "X", "items": "oops"})


def test_import_export_roundtrip_and_new_id(tmp_path: Path) -> None:
    preset = presets.Preset(id="p-old", name="Экспорт", items=[_item("T1")])
    target = tmp_path / "preset.json"
    presets.export_preset(preset, target)
    imported = presets.import_preset(target)
    assert imported.name == "Экспорт"
    assert imported.id != "p-old"
    assert [i.title for i in imported.items] == ["T1"]

    broken = tmp_path / "broken.json"
    broken.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError):
        presets.import_preset(broken)


def test_preset_from_state_reads_journal_and_reports_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    journal.record_apply("themes", "T1", "s-1", ok=True)
    journal.record_apply("cursors", "Missing", "s-2", ok=True)

    class FakeDb:
        def query(self, **kw: Any) -> list[CatalogItem]:
            if kw.get("category") == "themes":
                return [_item("T1")]
            return []

    preset, missing = presets.preset_from_state(FakeDb(), "  Сборка ")  # type: ignore[arg-type]
    assert preset.name == "Сборка"
    assert [i.title for i in preset.items] == ["T1"]
    assert missing == ["Missing (cursors)"]


def test_apply_preset_runs_each_item_and_records_journal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(presets, "resolve_item", lambda item: FakeResolved())
    kernel = FakeKernel()
    preset = presets.Preset(id="p-1", name="Набор", items=[_item("T1"), _item("C1", "cursors")])
    result = presets.apply_preset(preset, kernel, confirm_warn=True)
    assert result.applied == ["T1", "C1"]
    assert result.snapshots == [
        ("themes", "T1", "snap-1"),
        ("cursors", "C1", "snap-2"),
    ]
    assert [a["category"] for a in kernel.applied] == ["themes", "cursors"]
    last = journal.read_last(1)[0]
    assert last.action == "preset" and last.title == "Набор" and last.status == "ok"


def test_apply_preset_rolls_back_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(presets, "resolve_item", lambda item: FakeResolved())
    kernel = FakeKernel(fail_on=2)
    preset = presets.Preset(id="p-1", name="Набор", items=[_item("T1"), _item("C1", "cursors")])
    with pytest.raises(presets.PresetError) as exc:
        presets.apply_preset(preset, kernel, confirm_warn=True)
    assert exc.value.applied == ["T1", "C1"]
    assert exc.value.rolled_back is True
    assert kernel.restored == ["snap-1"]


def test_apply_empty_preset_raises() -> None:
    with pytest.raises(presets.PresetError):
        presets.apply_preset(presets.Preset(id="p-1", name="Пусто"))
