from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

from assets import strings
from core import journal, updater
from core.config import Config


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def fake_window() -> Any:
    from ui import main_window as mod

    window = mod.MainWindow.__new__(mod.MainWindow)
    window._cfg = Config()
    window._lang_combo = type("Combo", (), {"itemData": lambda self, _: "en"})()
    window._lang_restart_hint = False
    status = type("Status",
        (),
        {"showMessage": lambda self,
        message,
        timeout=0: setattr(self,
        "last",
        (message,
        timeout))})()
    window.statusBar = lambda: status
    window._status = status
    return window


def test_crawl_done_summarises_and_reloads(monkeypatch: pytest.MonkeyPatch, qapp: QApplication) -> None:

    window = fake_window()
    window._grids = {"themes": type("Grid", (), {"reload": lambda self: setattr(self, "reloaded", True)})()}
    window._refresh_statusbar = lambda: setattr(window, "refreshed", True)
    window._on_crawl_done({"themes": 3, "github": 0, "vk": -1})
    assert strings.CRAWL_DONE.format(total=3) in window._status.last[0]
    assert "vk" in window._status.last[0]
    assert window._grids["themes"].reloaded is True
    assert window.refreshed is True


def test_language_palette_and_theme_handlers_save(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication) -> None:
    from ui import main_window as mod

    window = fake_window()
    saved: list[Config] = []
    monkeypatch.setattr(mod.config, "save", lambda cfg: saved.append(cfg))
    window._on_language_change(0)
    assert window._cfg.language == "en"
    assert window._lang_restart_hint is True
    assert saved

    window._palette_combo = type("Combo", (), {"itemData": lambda self, _: "aurora"})()
    window._apply_current_theme = lambda: setattr(window, "theme_applied", True)
    window._on_palette_change(0)
    assert window._cfg.palette == "aurora"
    assert window.theme_applied is True

    window._theme_buttons = {}
    window._watcher = type("Watcher",
        (),
        {"start": lambda self: setattr(self,
        "started",
        True),
        "stop": lambda self: setattr(self,
        "stopped",
        True),
        "current_is_light": lambda self: False})()
    window._set_theme_mode("dark")
    assert window._cfg.theme_mode == "dark"
    assert window._watcher.stopped is True


def test_silent_update_result_only_reports_new_release(qapp: QApplication) -> None:

    window = fake_window()
    window._on_silent_update_result(object())
    assert not hasattr(window._status, "last")
    window._on_silent_update_result(updater.Release(tag="v99.0.0", version="99.0.0"))
    assert strings.UPDATE_AVAILABLE_HINT.format(version="99.0.0") in window._status.last[0]


def test_taskbar_tweaks_apply_all_values_and_report(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    from ui import main_window as mod

    window = fake_window()
    window._taskbar_checks = {
        name: type("Check", (), {"isChecked": lambda self, value=value: value})()
        for name, value in {
            "small_icons": True,
            "glom_always": False,
            "transparency": True,
            "show_seconds": False,
        }.items()
    }
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(mod.kernel, "KERNEL_AVAILABLE", True)
    monkeypatch.setattr(
        mod.kernel,
        "apply",
        lambda category, **payload: calls.append((category, payload)) or {},
    )
    window._apply_taskbar_tweaks()
    assert calls == [
        ("taskbar", {"name": "small_icons", "value": 1}),
        ("taskbar", {"name": "glom_always", "value": 0}),
        ("taskbar", {"name": "transparency", "value": 1}),
        ("taskbar", {"name": "show_seconds", "value": 0}),
    ]
    assert window._status.last[0] == strings.TASKBAR_APPLIED


def test_taskbar_tweaks_report_kernel_error(monkeypatch: pytest.MonkeyPatch, qapp: QApplication) -> None:
    from ui import main_window as mod

    window = fake_window()
    window._taskbar_checks = {
        "small_icons": type("Check", (), {"isChecked": lambda self: True})(),
    }
    monkeypatch.setattr(mod.kernel, "KERNEL_AVAILABLE", True)
    monkeypatch.setattr(
        mod.kernel,
        "apply",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("denied")),
    )
    window._apply_taskbar_tweaks()
    assert strings.TASKBAR_FAILED.format(message="denied") == window._status.last[0]


def test_taskbar_tweaks_are_disabled_without_kernel(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    from ui import main_window as mod

    window = fake_window()
    window._taskbar_checks = {}
    monkeypatch.setattr(mod.kernel, "KERNEL_AVAILABLE", False)
    window._apply_taskbar_tweaks()
    assert window._status.last[0] == strings.HEADER_KERNEL_DOWN


def test_kernel_dry_run_taskbar_forwards_to_core(monkeypatch: pytest.MonkeyPatch) -> None:
    from core import kernel

    class Core:
        def plan_taskbar_tweak(self, name: str, value: int) -> dict[str, object]:
            return {"steps_done": [f"{name}={value}"], "snapshot_id": ""}

    monkeypatch.setattr(kernel, "_core", Core())
    monkeypatch.setattr(kernel, "KERNEL_AVAILABLE", True)
    assert kernel.plan_taskbar_tweak("show_seconds", 1) == {
        "steps_done": ["show_seconds=1"],
        "snapshot_id": "",
    }


def test_statusbar_uses_last_journal_or_kernel(monkeypatch: pytest.MonkeyPatch, qapp: QApplication) -> None:
    from ui import main_window as mod

    window = fake_window()
    entry = journal.JournalEntry(1.0, "apply", "themes", "Theme", "s-1", "ok")
    monkeypatch.setattr(mod.journal, "read_last", lambda _: [entry])
    window._refresh_statusbar()
    assert "Theme" in window._status.last[0]

    monkeypatch.setattr(mod.journal, "read_last", lambda _: [])
    monkeypatch.setattr(mod.kernel, "KERNEL_AVAILABLE", True)
    window._refresh_statusbar()
    assert window._status.last[0] == strings.HEADER_KERNEL_OK


def test_catalog_view_change_saves_and_applies_to_all_grids(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    from core import config as cfg_mod

    window = fake_window()
    saved: list[Config] = []
    monkeypatch.setattr(cfg_mod, "save", lambda cfg: saved.append(cfg))
    calls: list[dict[str, str]] = []

    class Grid:
        def set_view(self, **kwargs: str) -> None:
            calls.append(kwargs)

    window._grids = {"themes": Grid(), "cursors": Grid()}
    window._view_combos = {}

    window._on_view_change("sort", "name")
    assert window._cfg.catalog_sort == "name"
    assert saved and calls == [{"sort": "name"}, {"sort": "name"}]

    window._on_view_change("os", "win11")
    assert window._cfg.catalog_os_filter == "win11"
    assert calls[-1] == {"os_filter": "win11"}

    window._on_view_change("source", "vk")
    assert window._cfg.catalog_source_filter == "vk"
    assert calls[-1] == {"source": "vk"}

    # Неизвестное значение (None из itemData) игнорируется.
    before = len(saved)
    window._on_view_change("link", None)
    assert len(saved) == before

    # Сброс возвращает фильтры к дефолтам, сортировка остаётся.
    calls.clear()
    window._reset_catalog_filters()
    assert window._cfg.catalog_os_filter == "any"
    assert window._cfg.catalog_link_filter == "any"
    assert window._cfg.catalog_source_filter == ""
    assert window._cfg.catalog_installed_filter == "any"
    assert window._cfg.catalog_sort == "name"
    assert len(calls) == len(window._grids)


def test_category_tab_builds_filter_combos_and_wires_signals(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    from PySide6.QtWidgets import QWidget

    from core import config as cfg_mod

    window = fake_window()
    monkeypatch.setattr(cfg_mod, "save", lambda cfg: None)
    calls: list[dict[str, str]] = []

    class Grid(QWidget):
        def set_view(self, **kwargs: str) -> None:
            calls.append(kwargs)

        def set_search(self, text: str) -> None:
            pass

    window._cfg.catalog_source_filter = "vk"
    window._view_combos = {}
    window._grids = {"themes": Grid()}

    class Db:
        def sources(self, cat: str) -> list[str]:
            return ["github", "vk"]

    window._db = Db()
    page = window._wrap_category_tab("themes", Grid())
    assert page is not None
    combos = window._view_combos["themes"]
    assert set(combos) == {"sort", "os", "link", "source", "installed"}
    source_combo = combos["source"]
    assert [source_combo.itemData(i) for i in range(source_combo.count())] == [
        "", "github", "vk",
    ]
    assert source_combo.currentData() == "vk"

    # Выбор в комбобоксе применяется к сетке и к конфигу.
    sort_combo = combos["sort"]
    sort_combo.setCurrentIndex(sort_combo.findData("name"))
    assert window._cfg.catalog_sort == "name"
    assert calls and calls[-1] == {"sort": "name"}


def test_export_diagnostics_reports_path_and_error(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    from ui import main_window as mod

    window = fake_window()
    window._db = None
    monkeypatch.setattr(mod.diagnostics, "default_export_path", lambda: "diag.json")
    monkeypatch.setattr(mod.diagnostics, "export_diagnostics", lambda *_a, **_k: "diag.json")
    window._export_diagnostics()
    assert window._status.last[0] == strings.DIAG_EXPORTED.format(path="diag.json")

    def boom(*_a: Any, **_k: Any) -> None:
        raise OSError("нет места")

    monkeypatch.setattr(mod.diagnostics, "export_diagnostics", boom)
    window._export_diagnostics()
    assert "нет места" in window._status.last[0]


def test_rollback_last_without_installs_says_nothing_to_roll_back(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    from ui import main_window as mod

    window = fake_window()
    monkeypatch.setattr(mod.kernel, "KERNEL_AVAILABLE", True)
    monkeypatch.setattr(mod.journal, "last_apply", lambda: None)
    window._rollback_last()
    assert window._status.last[0] == strings.ROLLBACK_LAST_NOTHING


def test_rollback_last_needs_kernel(monkeypatch: pytest.MonkeyPatch, qapp: QApplication) -> None:
    from ui import main_window as mod

    window = fake_window()
    monkeypatch.setattr(mod.kernel, "KERNEL_AVAILABLE", False)
    window._rollback_last()
    assert window._status.last[0] == strings.HEADER_KERNEL_DOWN


def test_focus_search_focuses_visible_editor(qapp: QApplication) -> None:
    class Edit:
        def __init__(self, visible: bool) -> None:
            self._visible = visible
            self.focused = False
            self.selected = False

        def isVisible(self) -> bool:
            return self._visible

        def setFocus(self) -> None:
            self.focused = True

        def selectAll(self) -> None:
            self.selected = True

    window = fake_window()
    hidden = Edit(False)
    visible = Edit(True)
    window._tabs = type("Tabs", (), {"currentWidget": lambda self: None})()
    window._search_edits = {"themes": hidden, "cursors": visible}
    window._focus_search()
    assert hidden.focused is False
    assert visible.focused is True and visible.selected is True
