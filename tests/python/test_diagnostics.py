"""Экспорт диагностики и автоотчёт при ошибке (3.11).

Проверяем, что отчёт собирается без ядра, что секреты (токены) вырезаются
до сериализации и что файл действительно пишется на диск.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core import config, diagnostics, journal
from core.config import Config


def test_mask_secrets_hides_tokens_recursively() -> None:
    data = {
        "github_token": "ghp_secret",
        "vk_token": "vk-secret",
        "nested": {"api_key": "abc", "list": [{"password": "pw"}]},
        "plain": "ok",
        "empty_token": "",
    }
    masked = diagnostics.mask_secrets(data)
    assert masked["github_token"] == "***"
    assert masked["vk_token"] == "***"
    assert masked["nested"]["api_key"] == "***"
    assert masked["nested"]["list"][0]["password"] == "***"
    assert masked["plain"] == "ok"
    assert masked["empty_token"] == ""


def test_collect_diagnostics_has_sections_and_no_secrets(tmp_path: Path) -> None:
    cfg = Config(github_token="ghp_secret", vk_token="vk-secret")
    report = diagnostics.collect_diagnostics(cfg, None, error="boom")
    assert report["app"]["name"] == diagnostics.strings.APP_NAME
    assert report["app"]["version"] == diagnostics.strings.APP_VERSION
    assert report["error"] == "boom"
    assert "system" in report and "config" in report
    assert "sources" in report and "journal" in report
    text = diagnostics.diagnostics_text(report)
    assert "ghp_secret" not in text
    assert "vk-secret" not in text
    assert "***" in text


def test_collect_diagnostics_includes_journal_tail(tmp_path: Path) -> None:
    journal.record_apply("cursors", "BlueArchive", "s-1", ok=True, details="ok")
    report = diagnostics.collect_diagnostics(Config(), None, include_log=False)
    assert any(entry["title"] == "BlueArchive" for entry in report["journal"])
    assert "log_tail" not in report


def test_collect_diagnostics_includes_log_tail(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "veneer.log").write_text("line1\nline2\nline3\n", encoding="utf-8")
    import core.diagnostics as mod

    original = mod.config.LOGS_DIR
    mod.config.LOGS_DIR = log_dir
    try:
        report = mod.collect_diagnostics(Config(), include_log=True)
    finally:
        mod.config.LOGS_DIR = original
    assert report["log_tail"] == "line1\nline2\nline3"


def test_log_tail_masks_tokens_from_older_log_lines(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "veneer.log").write_text(
        "GET https://api.vk.com/method/wall.get?access_token=OLDTOKEN&v=5\n", encoding="utf-8"
    )
    import core.diagnostics as mod

    original = mod.config.LOGS_DIR
    mod.config.LOGS_DIR = log_dir
    try:
        report = mod.collect_diagnostics(Config(), include_log=True)
    finally:
        mod.config.LOGS_DIR = original
    assert "OLDTOKEN" not in report["log_tail"]
    assert "access_token=***" in report["log_tail"]


def test_export_diagnostics_writes_json_file(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "diag.json"
    path = diagnostics.export_diagnostics(target, Config(github_token="x"), None, error="oops")
    assert path == target
    data: dict[str, Any] = json.loads(target.read_text(encoding="utf-8"))
    assert data["error"] == "oops"
    assert data["config"]["github_token"] == "***"


def test_default_export_path_is_unique_and_under_downloads() -> None:
    path = diagnostics.default_export_path()
    assert path.name.startswith("veneer-diagnostics-")
    assert path.suffix == ".json"
    assert path.parent == config.DOWNLOADS_DIR


def test_diagnostics_survive_missing_kernel(monkeypatch: Any) -> None:
    def boom() -> Any:
        raise RuntimeError("нет ядра")

    monkeypatch.setattr(diagnostics.kernel, "get_system_info", boom)
    report = diagnostics.collect_diagnostics(Config(), include_log=False)
    assert "error" in report["system"]["windows"]
