"""Регрессии QA-прохода: повреждённый конфиг, длинные имена файлов,
режим темы «как в системе», первый опрос системной темы."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from core import config
from downloader.downloader import _shorten


def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("LOGS_DIR", "SNAPSHOTS_DIR", "DOWNLOADS_DIR"):
        monkeypatch.setattr(config, name, tmp_path / name.lower())
    cfg_path = tmp_path / "config.json"
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    monkeypatch.setattr(config, "CONFIG_PATH", cfg_path)
    return cfg_path


def test_config_corrupt_json_falls_back_and_keeps_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    cfg_path = _isolate(tmp_path, monkeypatch)
    cfg_path.write_text("{ битый json", encoding="utf-8")
    with caplog.at_level("WARNING"):
        cfg = config.load()
    assert cfg.theme_mode == "system"
    backup = cfg_path.with_suffix(".json.bad")
    assert backup.read_text(encoding="utf-8") == "{ битый json"
    assert any("config.json повреждён" in r.message for r in caplog.records)


def test_config_wrong_root_type_and_bad_theme_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_path = _isolate(tmp_path, monkeypatch)
    cfg_path.write_text("[1, 2, 3]", encoding="utf-8")
    assert config.load().theme_mode == "system"
    assert cfg_path.with_suffix(".json.bad").exists()

    cfg_path.with_suffix(".json.bad").unlink()
    cfg_path.write_text(json.dumps({"theme_mode": "neon"}), encoding="utf-8")
    assert config.load().theme_mode == "system"


def test_shorten_keeps_extension() -> None:
    long_name = "a" * 300 + ".zip"
    out = _shorten(long_name)
    assert len(out) <= 180
    assert out.endswith(".zip")
    assert _shorten("Fluent.zip") == "Fluent.zip"
    assert _shorten("x" * 200) == "x" * 180  # без расширения — просто резка
    assert _shorten("a" * 190 + ".theme").endswith(".theme")


def test_resolve_mode_system_uses_system_flag() -> None:
    from ui.theme import resolve_mode

    assert resolve_mode("light", False) == "light"
    assert resolve_mode("dark", True) == "dark"
    assert resolve_mode("system", True) == "light"
    assert resolve_mode("system", False) == "dark"


class _Info:
    def __init__(self, light: bool) -> None:
        self.apps_use_light_theme = light


def test_theme_watcher_first_poll_reports_system_theme(monkeypatch: pytest.MonkeyPatch) -> None:
    from core import kernel as kernel_mod
    from ui.theme import SystemThemeWatcher

    state: dict[str, Any] = {"light": False}
    monkeypatch.setattr(kernel_mod, "KERNEL_AVAILABLE", True)
    monkeypatch.setattr(kernel_mod, "get_system_info", lambda: _Info(state["light"]))

    seen: list[bool] = []
    watcher = SystemThemeWatcher(config.Config(), seen.append)
    # Свежий watcher без зонда: первый опрос сообщает реальное состояние системы,
    # а не оставляет окно «светлым по умолчанию».
    watcher._poll()
    assert seen == [False]
    watcher._poll()  # без изменений — молчим
    assert seen == [False]
    state["light"] = True
    watcher._poll()
    assert seen == [False, True]
    assert watcher.current_is_light() is True

    # Зонд current_is_light() задаёт базу: следующий опрос не дублирует применение.
    seen2: list[bool] = []
    watcher2 = SystemThemeWatcher(config.Config(), seen2.append)
    assert watcher2.current_is_light() is True
    watcher2._poll()
    assert seen2 == []
    state["light"] = False
    watcher2._poll()
    assert seen2 == [False]
