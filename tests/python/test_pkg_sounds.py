"""Звуки: алиасы имён → события ядра, нераспознанное в warnings."""
from __future__ import annotations

from pathlib import Path

import pytest

from catalog.models import CatalogItem
from packages.formats import sounds


def _item() -> CatalogItem:
    return CatalogItem(title="Схема", category="sounds", source_url="u")


def _wav(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"RIFF")
    return path


@pytest.mark.parametrize(
    ("stem", "expected"),
    [
        ("Windows Start", "SystemStart"),
        ("windows_start", "SystemStart"),
        ("start", "SystemStart"),
        ("Windows Logon", "WindowsLogon"),
        ("Windows Logoff", "WindowsLogoff"),
        ("Windows Unlock", "WindowsUnlock"),
        ("Windows Lock", "WindowsLock"),
        ("Windows Start Menu", "SystemStartMenu"),
        ("windows warning", "SystemExclamation"),
        ("Windows Question", "SystemQuestion"),
        ("Windows Critical Stop", "SystemHand"),
        ("Windows Information", "SystemAsterisk"),
        ("mail", "MailBeep"),
        ("theme change", "ChangeTheme"),
        ("notification", "SystemNotification"),
        ("exit", "SystemExit"),
        ("SystemStart", "SystemStart"),
        ("beep1", None),
    ],
)
def test_event_for_stem(stem: str, expected: str | None) -> None:
    assert sounds.event_for_stem(stem) == expected


def test_build_maps_and_sorts_by_event_order(tmp_path: Path) -> None:
    files = [
        _wav(tmp_path / "Windows Start.wav"),
        _wav(tmp_path / "windows logon.wav"),
        _wav(tmp_path / "mystery.wav"),
    ]
    payload, warnings = sounds.build(tmp_path, files, _item())
    entries = payload["entries"]
    # порядок как в SOUND_EVENTS: SystemStart раньше WindowsLogon
    assert [e for e, _ in entries] == ["SystemStart", "WindowsLogon"]
    assert any("mystery.wav" in w for w in warnings)


def test_build_with_nothing_recognized_returns_empty(tmp_path: Path) -> None:
    files = [_wav(tmp_path / "1.wav"), _wav(tmp_path / "2.wav")]
    payload, warnings = sounds.build(tmp_path, files, _item())
    assert payload == {}
    assert warnings


def test_duplicate_event_keeps_first_alphabetically(tmp_path: Path) -> None:
    a = _wav(tmp_path / "a start.wav")
    b = _wav(tmp_path / "b start.wav")
    payload, warnings = sounds.build(tmp_path, [b, a], _item())
    assert payload["entries"] == [("SystemStart", str(a))]
    assert any("несколько файлов" in w for w in warnings)


def test_non_wav_files_ignored(tmp_path: Path) -> None:
    files = [_wav(tmp_path / "start.wav"), tmp_path / "readme.txt"]
    files[1].write_text("hi", encoding="utf-8")
    payload, warnings = sounds.build(tmp_path, files, _item())
    assert payload["entries"] == [("SystemStart", str(files[0]))]
    assert warnings == []
