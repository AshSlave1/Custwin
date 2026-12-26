"""Палитры и QSS-шаблон: все токены подставляются, конфиг валидирует ключ."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from core import config
from ui import palettes
from ui.theme import ASSETS_DIR, load_qss

_TOKEN_RE = re.compile(r"@[A-Z0-9_]+@")


@pytest.mark.parametrize("mode", ["dark", "light"])
@pytest.mark.parametrize("key", list(palettes.PALETTE_ORDER))
def test_every_palette_renders_without_unresolved_tokens(key: str, mode: str) -> None:
    qss = load_qss(mode, accent="", palette=key)
    assert qss
    assert not _TOKEN_RE.findall(qss), f"неподставленные токены: {_TOKEN_RE.findall(qss)}"


def test_custom_accent_and_legacy_default() -> None:
    pal = palettes.get("neon")
    # Пользовательский акцент перекрывает акцент палитры.
    assert pal.accent_dark in palettes.tokens("neon", "dark", "")["ACCENT"]
    assert palettes.tokens("neon", "dark", "#12AB34")["ACCENT"] == "#12AB34"
    # Старый дефолт Windows 10 (#0078D7) не считается выбором пользователя.
    assert palettes.tokens("neon", "dark", palettes.LEGACY_ACCENT)["ACCENT"] == pal.accent_dark
    aurora_light = palettes.get("aurora").accent_light
    assert palettes.tokens("aurora", "light", palettes.LEGACY_ACCENT)["ACCENT"] == aurora_light


def test_unknown_palette_falls_back() -> None:
    assert palettes.get("nope").key == palettes.DEFAULT_PALETTE
    assert palettes.get(None).key == palettes.DEFAULT_PALETTE


def test_mix_endpoints() -> None:
    assert palettes.mix("#000000", "#FFFFFF", 0.0) == "#000000"
    assert palettes.mix("#000000", "#FFFFFF", 1.0) == "#FFFFFF"
    assert palettes.mix("#000000", "#FFFFFF", 0.5) == "#808080"


def test_template_exists_in_assets() -> None:
    assert (ASSETS_DIR / "qss" / "theme.qss").is_file()


def test_config_validates_palette(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(config, "SNAPSHOTS_DIR", tmp_path / "snapshots")
    monkeypatch.setattr(config, "DOWNLOADS_DIR", tmp_path / "downloads")
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "catalog.sqlite3")
    cfg_path = tmp_path / "config.json"

    assert config.load().palette == "neon"  # дефолт при отсутствии файла
    cfg_path.write_text('{"palette": "aurora"}', encoding="utf-8")
    assert config.load().palette == "aurora"
    cfg_path.write_text('{"palette": "нет-такой"}', encoding="utf-8")
    assert config.load().palette == "neon"


def test_config_drops_legacy_and_invalid_accent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Акцент: пусто → из палитры; старый #0078D7 и мусор → тоже пусто; валидный hex живёт."""
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(config, "SNAPSHOTS_DIR", tmp_path / "snapshots")
    monkeypatch.setattr(config, "DOWNLOADS_DIR", tmp_path / "downloads")
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "catalog.sqlite3")
    cfg_path = tmp_path / "config.json"

    assert config.load().accent_color == ""  # дефолт пуст → цвет палитры
    cfg_path.write_text('{"accent_color": "#0078D7"}', encoding="utf-8")
    assert config.load().accent_color == ""
    cfg_path.write_text('{"accent_color": "#12ab34"}', encoding="utf-8")
    assert config.load().accent_color == "#12ab34"
    cfg_path.write_text('{"accent_color": "не цвет"}', encoding="utf-8")
    assert config.load().accent_color == ""
    cfg_path.write_text('{"accent_color": "#fff"}', encoding="utf-8")
    assert config.load().accent_color == "#fff"
