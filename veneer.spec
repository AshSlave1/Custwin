# PyInstaller single-directory дистрибутив: pyinstaller veneer.spec
# Результат: dist/Veneer/ (запуск — Veneer.exe). DLL ядра (veneer_core.pyd)
# попадает в папку автоматически как зависимость импорта в main.py → kernel.py.
import sys
from pathlib import Path

ROOT = Path(SPECPATH)

# DLL хука темы ищутся рядом с exe (x64/, x86/, proxy-x64/, proxy-x86/ — см.
# core/src/theme_hook.rs::HOOK_X64_LAYOUT). Собираются отдельно (native/README.md),
# поэтому кладём их в дистрибутив, только если они уже собраны в native/build.
_native_build = ROOT / "native" / "build"
_native_datas = [
    (str(_native_build / "x64" / "VeneerThemeHook.dll"), "x64"),
    (str(_native_build / "x86" / "VeneerThemeHook.dll"), "x86"),
    (str(_native_build / "proxy-x64" / "VeneerThemeProxy.dll"), "proxy-x64"),
    (str(_native_build / "proxy-x86" / "VeneerThemeProxy.dll"), "proxy-x86"),
]
_missing = [src for src, _ in _native_datas if not Path(src).is_file()]
if _missing:
    print("WARNING: не собраны DLL хука темы, установка хука в дистрибутиве будет недоступна:")
    for p in _missing:
        print("  ", p)
datas = [
    (str(ROOT / "src" / "assets"), "assets"),
    (str(ROOT / "native" / "COPYING.LGPL-2.1"), "licenses"),
    (str(ROOT / "THIRD-PARTY-NOTICES.md"), "licenses"),
    *(_pair for _pair in _native_datas if Path(_pair[0]).is_file()),
]

a = Analysis(
    [str(ROOT / "src" / "main.py")],
    pathex=[str(ROOT / "src")],
    hiddenimports=["veneer_core"],
    datas=datas,
    excludes=["tkinter", "matplotlib"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Veneer",
    console=False,  # GUI-приложение, консоль не нужна
    icon=str(ROOT / "src" / "assets" / "icons" / "app.ico")
    if sys.platform == "win32"
    else str(ROOT / "src" / "assets" / "icons" / "app.svg"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    name="Veneer",
)
