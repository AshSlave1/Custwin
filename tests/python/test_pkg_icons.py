"""Иконки: разбор `.ip`-набора и честные отказы."""
from __future__ import annotations

from pathlib import Path

from catalog.models import CatalogItem
from packages.formats import icons


def _item() -> CatalogItem:
    return CatalogItem(title="Пак", category="icons", source_url="u")


def _write(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding=encoding)
    return path


IP_TEXT = """\
[Computer]
target=Computer.lnk
icon=icons/computer.ico
offset=0

[Recycle Bin]
file=Recycle.lnk
icon=icons/recycle.ico
index=7
"""


def test_parse_ip_matches_kernel_format() -> None:
    entries = icons.parse_ip(IP_TEXT)
    assert entries == [
        {"target": "Computer.lnk", "icon": "icons/computer.ico", "index": 0},
        {"target": "Recycle.lnk", "icon": "icons/recycle.ico", "index": 7},
    ]


def test_build_accepts_pack_with_existing_targets(tmp_path: Path) -> None:
    ip = _write(tmp_path / "pack.ip", IP_TEXT)
    lnk = _write(tmp_path / "Computer.lnk", "x")
    _write(tmp_path / "Recycle.lnk", "x")
    _write(tmp_path / "icons/computer.ico", "x")
    _write(tmp_path / "icons/recycle.ico", "x")

    payload, warnings = icons.build(tmp_path, [ip, lnk], _item())
    assert payload == {"path": str(ip)}
    assert warnings == []


def test_build_skips_missing_targets_with_warnings(tmp_path: Path) -> None:
    ip = _write(tmp_path / "pack.ip", IP_TEXT)
    _write(tmp_path / "Computer.lnk", "x")
    _write(tmp_path / "icons/computer.ico", "x")

    payload, warnings = icons.build(tmp_path, [ip], _item())
    assert payload == {"path": str(ip)}
    assert any("Recycle.lnk" in w for w in warnings)


def test_build_rejects_pack_without_any_applicable_entry(tmp_path: Path) -> None:
    ip = _write(tmp_path / "pack.ip", IP_TEXT)
    payload, warnings = icons.build(tmp_path, [ip], _item())
    assert payload == {}
    assert any("нечего" in w or "ни одного" in w for w in warnings)


def test_ico_without_ip_is_honest_refusal(tmp_path: Path) -> None:
    ico = _write(tmp_path / "app.ico", "x")
    payload, warnings = icons.build(tmp_path, [ico], _item())
    assert payload == {}
    assert any(".ico" in w for w in warnings)


def test_unsafe_paths_rejected(tmp_path: Path) -> None:
    text = "[Evil]\ntarget=..\\evil.lnk\nicon=..\\evil.ico\n"
    ip = _write(tmp_path / "pack.ip", text)
    payload, warnings = icons.build(tmp_path, [ip], _item())
    assert payload == {}
    assert any("небезопасный" in w for w in warnings)


def test_best_pack_chosen_by_applicable_count(tmp_path: Path) -> None:
    _write(tmp_path / "Computer.lnk", "x")
    _write(tmp_path / "icons/computer.ico", "x")
    small = _write(tmp_path / "small.ip", "[A]\ntarget=Missing.lnk\nicon=x.ico\n")
    big = _write(tmp_path / "big.ip", "[A]\ntarget=Computer.lnk\nicon=icons/computer.ico\n")
    payload, _ = icons.build(tmp_path, [small, big], _item())
    assert payload == {"path": str(big)}


def test_index_defaults_to_zero_on_garbage(tmp_path: Path) -> None:
    ip = _write(tmp_path / "p.ip", "[A]\ntarget=a.lnk\nicon=a.ico\nindex=abc\n")
    assert icons.parse_ip(ip.read_text(encoding="utf-8"))[0]["index"] == 0
