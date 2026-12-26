# PyInstaller single-directory дистрибутив: pyinstaller custmgr.spec
# Результат: dist/CustMgr/ (запуск — CustMgr.exe). DLL ядра (custmgr_core.pyd)
# попадает в папку автоматически как зависимость импорта в main.py → kernel.py.
import sys
from pathlib import Path

ROOT = Path(SPECPATH)

a = Analysis(
    [str(ROOT / "src" / "main.py")],
    pathex=[str(ROOT / "src")],
    hiddenimports=["custmgr_core"],
    datas=[
        (str(ROOT / "src" / "assets"), "assets"),
    ],
    excludes=["tkinter", "matplotlib"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CustMgr",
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
    name="CustMgr",
)
