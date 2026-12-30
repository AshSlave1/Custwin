"""Вкладка «Пресеты»: воркер применения, список, правка состава,
импорт/экспорт через UI-методы (без диалогов)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

import presets
from assets import strings
from catalog.models import CatalogItem


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _item(title: str, category: str = "themes") -> CatalogItem:
    return CatalogItem(
        title=title,
        category=category,
        source_url=f"https://example.org/{title}",
        download_url=f"https://example.org/{title}.zip",
    )


def test_preset_apply_worker_emits_result_and_localised_error(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    from ui import presets_tab as mod

    got: list[Any] = []
    monkeypatch.setattr(
        mod.presets,
        "apply_preset",
        lambda preset, **kw: type("R", (), {"applied": ["T1"], "warnings": []})(),
    )
    worker = mod.PresetApplyWorker(presets.Preset(id="p-1", name="N", items=[_item("T1")]))
    worker.done.connect(got.append)
    worker.run()
    assert len(got) == 1

    errors: list[str] = []
    monkeypatch.setattr(
        mod.presets,
        "apply_preset",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("unknown failure")),
    )
    worker = mod.PresetApplyWorker(presets.Preset(id="p-1", name="N"))
    worker.failed.connect(errors.append)
    worker.run()
    assert errors == ["unknown failure"]


def test_presets_tab_lists_and_edits_contents(qapp: QApplication) -> None:
    from ui import presets_tab as mod

    tab = mod.PresetsTab()
    assert tab._list.count() == 1
    assert tab._list.item(0).text() == strings.PRESETS_EMPTY

    presets.upsert_preset(presets.Preset(id="p-1", name="Мой", items=[_item("T1")]))
    tab.reload()
    assert tab._list.count() == 1
    assert "Мой" in tab._list.item(0).text()
    assert tab._items_list.count() == 1

    added = tab.add_items(tab._current_preset(), [_item("T1"), _item("C1", "cursors")])  # type: ignore[arg-type]
    assert added == 1
    assert [i.title for i in tab._current_preset().items] == ["T1", "C1"]  # type: ignore[union-attr]
    assert tab.add_items(tab._current_preset(), [_item("T1")]) == 0  # type: ignore[arg-type]
    assert tab._status.text() == strings.PRESETS_DUPLICATE

    tab._items_list.setCurrentRow(1)
    tab._remove_item()
    assert [i.title for i in tab._current_preset().items] == ["T1"]  # type: ignore[union-attr]
    assert tab._status.text() == strings.PRESETS_REMOVED


def test_presets_tab_import_and_export_paths(qapp: QApplication, tmp_path: Path) -> None:
    from ui import presets_tab as mod

    tab = mod.PresetsTab()
    source = presets.Preset(id="p-old", name="Из файла", items=[_item("T1")])
    file_path = tmp_path / "in.json"
    presets.export_preset(source, file_path)
    tab.import_path(file_path)
    assert tab._status.text() == strings.PRESETS_IMPORTED.format(name="Из файла")
    assert len(presets.load_presets()) == 1

    bad = tmp_path / "bad.json"
    bad.write_text("oops", encoding="utf-8")
    tab.import_path(bad)
    assert tab._status.text() == strings.PRESETS_IMPORT_INVALID.format(reason="не JSON")

    out_path = tmp_path / "out.json"
    tab.export_path(tab._current_preset(), out_path)  # type: ignore[arg-type]
    assert out_path.exists()
    assert tab._status.text() == strings.PRESETS_EXPORTED.format(path=str(out_path))


def test_presets_tab_apply_done_reports_count_and_signal(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    from ui import presets_tab as mod

    tab = mod.PresetsTab()
    emitted: list[bool] = []
    tab.applied = type("Signal", (), {"emit": lambda self: emitted.append(True)})()  # type: ignore[assignment]
    result = type("R", (), {"applied": ["T1", "C1"], "warnings": ["w1"]})()
    tab._on_applied(result)
    assert emitted == [True]
    assert strings.PRESETS_APPLIED.format(count=2) in tab._status.text()
    assert "w1" in tab._status.text()

    tab._on_apply_failed("сбой")
    assert tab._status.text() == "сбой"


def test_presets_tab_requires_name_when_building_from_state(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    from ui import presets_tab as mod

    tab = mod.PresetsTab()
    calls: list[tuple[Any, str]] = []
    monkeypatch.setattr(
        mod.QInputDialog,
        "getText",
        lambda *_args, **_kw: ("", True),
    )
    tab._create_from_state()
    assert tab._status.text() == strings.PRESETS_NAME_EMPTY

    monkeypatch.setattr(mod.QInputDialog, "getText", lambda *_a, **_kw: ("Сборка", True))
    monkeypatch.setattr(
        mod.presets,
        "preset_from_state",
        lambda db, name: (
            calls.append((db, name)) or presets.Preset(id="p-1", name=name, items=[_item("T1")]),
            ["Missing (cursors)"],
        ),
    )
    tab._create_from_state()
    assert calls and calls[0][1] == "Сборка"
    expected = strings.PRESETS_CREATED_MISSING.format(name="Сборка", missing="Missing (cursors)")
    assert expected in tab._status.text()
    assert len(presets.load_presets()) == 1

    monkeypatch.setattr(
        mod.presets,
        "preset_from_state",
        lambda db, name: (presets.Preset(id="p-2", name=name), []),
    )
    tab._create_from_state()
    assert tab._status.text() == strings.PRESETS_NOTHING_INSTALLED
