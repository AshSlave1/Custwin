"""Маршрутизация режимов применения (live / sandbox / dry_run) в `core.kernel`.

Проверяется только граница Python↔ядро: правильные ли аргументы уходят в
FFI-функции. Само поведение режимов живёт в Rust и покрыто там.
"""
from __future__ import annotations

from typing import Any

import pytest

from core import kernel


class FakeCore:
    """Запоминает вызовы FFI и возвращает пустой отчёт."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def _record(self, name: str, *args: Any) -> dict[str, Any]:
        self.calls.append((name, args))
        return {"steps_done": [], "snapshot_id": ""}

    def apply_cursor_scheme(self, *args: Any) -> dict[str, Any]:
        return self._record("apply_cursor_scheme", *args)

    def apply_sound_scheme(self, *args: Any) -> dict[str, Any]:
        return self._record("apply_sound_scheme", *args)

    def apply_wallpaper(self, *args: Any) -> dict[str, Any]:
        return self._record("apply_wallpaper", *args)

    def apply_accent(self, *args: Any) -> dict[str, Any]:
        return self._record("apply_accent", *args)

    def apply_taskbar_tweak(self, *args: Any) -> dict[str, Any]:
        return self._record("apply_taskbar_tweak", *args)

    def apply_icon_pack(self, *args: Any) -> dict[str, Any]:
        return self._record("apply_icon_pack", *args)

    def set_lnk_icon(self, *args: Any) -> dict[str, Any]:
        return self._record("set_lnk_icon", *args)

    def apply_theme_file(self, *args: Any) -> dict[str, Any]:
        return self._record("apply_theme_file", *args)

    def apply_unsigned_msstyles(self, *args: Any) -> dict[str, Any]:
        return self._record("apply_unsigned_msstyles", *args)

    def install_theme_files(self, *args: Any) -> dict[str, Any]:
        return self._record("install_theme_files", *args)


@pytest.fixture()
def fake_core(monkeypatch: pytest.MonkeyPatch) -> FakeCore:
    core = FakeCore()
    monkeypatch.setattr(kernel, "_core", core)
    return core


def test_apply_defaults_to_live(fake_core: FakeCore) -> None:
    kernel.apply("taskbar", name="show_seconds", value=1)
    assert fake_core.calls == [("apply_taskbar_tweak", ("show_seconds", 1, "live"))]


def test_apply_rejects_unknown_target(fake_core: FakeCore) -> None:
    with pytest.raises(ValueError, match="неизвестный режим"):
        kernel.apply("taskbar", target="sandbx", name="show_seconds", value=1)
    assert fake_core.calls == []


@pytest.mark.parametrize("mode", ["sandbox", "dry_run"])
def test_every_category_forwards_mode(fake_core: FakeCore, mode: str) -> None:
    kernel.apply("cursors", target=mode, name="Demo", entries=[("Arrow", "a.cur")])
    kernel.apply("sounds", target=mode, name="Demo", entries=[("SystemStart", "a.wav")])
    kernel.apply("wallpaper", target=mode, path="w.jpg", style="tile")
    kernel.apply(
        "accents", target=mode, hex="#123456", on_taskbar=False, on_titlebars=True
    )
    kernel.apply("taskbar", target=mode, name="small_icons", value=1)
    kernel.apply("icons", target=mode, path="pack.ip")
    kernel.apply("icons", target=mode, lnk="a.lnk", icon="i.ico", index=2)
    kernel.apply("themes", target=mode, path="t.theme")
    kernel.apply("themes", target=mode, path="s.msstyles", is_msstyles=True)
    kernel.install_theme_files("themes_dir", mode)

    assert [name for name, _ in fake_core.calls] == [
        "apply_cursor_scheme",
        "apply_sound_scheme",
        "apply_wallpaper",
        "apply_accent",
        "apply_taskbar_tweak",
        "apply_icon_pack",
        "set_lnk_icon",
        "apply_theme_file",
        "apply_unsigned_msstyles",
        "install_theme_files",
    ]
    # Режим — последний аргумент каждой FFI-функции.
    assert all(args[-1] == mode for _, args in fake_core.calls), fake_core.calls


def test_apply_keeps_payload_arguments(fake_core: FakeCore) -> None:
    kernel.apply(
        "accents", target="sandbox", hex="#AABBCC", on_taskbar=True, on_titlebars=True
    )
    kernel.apply("wallpaper", target="dry_run", path="w.jpg")
    kernel.apply("icons", target="dry_run", lnk="a.lnk", icon="i.ico")

    assert fake_core.calls == [
        ("apply_accent", ("#AABBCC", True, True, "sandbox")),
        ("apply_wallpaper", ("w.jpg", "fill", "dry_run")),
        ("set_lnk_icon", ("a.lnk", "i.ico", 0, "dry_run")),
    ]


def test_install_theme_files_validates_target(fake_core: FakeCore) -> None:
    with pytest.raises(ValueError, match="неизвестный режим"):
        kernel.install_theme_files("themes_dir", "livee")
    assert fake_core.calls == []


def test_apply_unknown_category(fake_core: FakeCore) -> None:
    with pytest.raises(ValueError, match="неизвестная категория"):
        kernel.apply("fonts", target="dry_run")
    assert fake_core.calls == []


def test_os_family_reads_kernel_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    assert kernel.os_family() == "win10"  # без ядра — честный дефолт

    class Core:
        def __init__(self, win11: bool) -> None:
            self._win11 = win11

        def get_system_info(self) -> dict[str, Any]:
            return {
                "build": 22631,
                "ubr": 1,
                "display_version": "23H2",
                "is_64bit": True,
                "dpi_percent": 100,
                "apps_use_light_theme": False,
                "system_uses_light_theme": False,
                "is_windows_11": self._win11,
            }

    monkeypatch.setattr(kernel, "_core", Core(True))
    assert kernel.os_family() == "win11"
    monkeypatch.setattr(kernel, "_core", Core(False))
    assert kernel.os_family() == "win10"

    class Broken:
        def get_system_info(self) -> dict[str, Any]:
            raise RuntimeError("ядро не отвечает")

    monkeypatch.setattr(kernel, "_core", Broken())
    assert kernel.os_family() == "win10"
