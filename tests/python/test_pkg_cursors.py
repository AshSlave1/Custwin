"""Курсоры: INF (построчно и строкой схемы), фолбэк по именам, честные отказы."""
from __future__ import annotations

from pathlib import Path

from catalog.models import CatalogItem
from packages.formats import cursors


def _item() -> CatalogItem:
    return CatalogItem(title="Набор", category="cursors", source_url="u")


def _touch(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _inf(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding=encoding)
    return path


PER_ROLE_INF = """\
; схема курсоров
[Version]
signature="$CHICAGO$"

[Scheme.Cur]
HKCU,"Control Panel\\Cursors","%arrow%",0x00020000,"%10%\\%CUR_DIR%\\arrow.cur"
HKCU,"Control Panel\\Cursors","%hand%",0x00020000,"%10%\\%CUR_DIR%\\hand.cur"
HKCU,"Control Panel\\Cursors","%wait%",0x00020000,"%10%\\%CUR_DIR%\\busy.ani"

[Strings]
CUR_DIR = "Cursors\\MySet"
arrow = "Arrow"
hand = "Hand"
wait = "Wait"
"""

SCHEME_NAMES = [
    "a", "h", "w", "c", "x", "i", "p", "n", "sns", "swe", "snwse", "snesw",
    "all", "up", "hd", "per",
]
SCHEME_LINE_INF = (
    "[Scheme.Reg]\n"
    'HKCU,"Control Panel\\\\Cursors\\\\Schemes","%SCHEME_NAME%",0x00020000,"'
    + ",".join(f"%10%\\\\%CUR_DIR%\\\\{n}.cur" for n in SCHEME_NAMES)
    + '"\n\n[Strings]\nCUR_DIR = "Cursors\\Full"\n'
)


def test_per_role_inf_resolves_via_strings(tmp_path: Path) -> None:
    _touch(tmp_path / "arrow.cur")
    _touch(tmp_path / "hand.cur")
    _touch(tmp_path / "busy.ani")
    inf = _inf(tmp_path / "scheme.inf", PER_ROLE_INF)

    payload, warnings = cursors.build(tmp_path, [inf, tmp_path / "arrow.cur",
                                                tmp_path / "hand.cur", tmp_path / "busy.ani"], _item())
    assert payload["name"] == "Набор"
    pairs = dict(payload["entries"])
    assert pairs["Arrow"].endswith("arrow.cur")
    assert pairs["Hand"].endswith("hand.cur")
    assert pairs["Wait"].endswith("busy.ani")
    assert any("роли не заданы" in w for w in warnings)


def test_scheme_line_requires_exactly_16_paths(tmp_path: Path) -> None:
    files = [_touch(tmp_path / f"{n}.cur") for n in SCHEME_NAMES]
    inf = _inf(tmp_path / "full.inf", SCHEME_LINE_INF)

    payload, warnings = cursors.build(tmp_path, [inf, *files], _item())
    pairs = dict(payload["entries"])
    assert len(pairs) == 16
    assert pairs["Arrow"].endswith("a.cur")
    assert pairs["Person"].endswith("per.cur")
    assert not any("не заданы" in w for w in warnings)


def test_scheme_line_with_wrong_count_falls_back_to_names(tmp_path: Path) -> None:
    # 7z-подобный мусор: в значении нет разделителей-путей → позиционная схема не срабатывает
    bad = """[Scheme.Reg]
HKCU,"Control Panel\\Cursors\\Schemes","x",0x00020000,"%10%\\broken"
"""
    a = _touch(tmp_path / "arrow.cur")
    b = _touch(tmp_path / "hand.cur")
    inf = _inf(tmp_path / "bad.inf", bad)
    payload, warnings = cursors.build(tmp_path, [inf, a, b], _item())
    pairs = dict(payload["entries"])
    assert set(pairs) == {"Arrow", "Hand"}


def test_scheme_line_15_paths_maps_by_position_from_arrow(tmp_path: Path) -> None:
    # Blue Archive: 15 путей без Person — роли идут с Arrow, а не сдвигаются.
    names = ["ptr", "hlp", "wrk", "bsy", "crs", "txt", "pen", "no", "ns", "we",
             "nwse", "nesw", "all", "alt", "lnk"]
    files = [_touch(tmp_path / f"{n}.cur") for n in names]
    line = '[Scheme.Reg]\nHKCU,"Control Panel\\\\Cursors\\\\Schemes","%SCHEME_NAME%",0x00020000,"' \
        + ",".join(f"%10%\\\\{n}.cur" for n in names) + '"\n'
    inf = _inf(tmp_path / "Install.inf", line)
    payload, warnings = cursors.build(tmp_path, [inf, *files], _item())
    pairs = dict(payload["entries"])
    assert pairs["Arrow"].endswith("ptr.cur")
    assert pairs["Help"].endswith("hlp.cur")
    assert pairs["Hand"].endswith("lnk.cur")
    assert "Person" not in pairs
    assert any("Person" in w for w in warnings)


def test_root_install_inf_wins_over_optional_variants(tmp_path: Path) -> None:
    # В корне Install.inf, в Optional\ много вариантов: берётся корневой, а файлы
    # ищутся в его папке, а не «первый встреченный по имени» из Optional.
    root_arrow = _touch(tmp_path / "millennium_base.cur")
    _touch(tmp_path / "Optional" / "cat.ani")
    _touch(tmp_path / "Optional" / "millennium_base.cur")
    line = (
        '[Scheme.Reg]\nHKCU,"Control Panel\\\\Cursors\\\\Schemes","%SCHEME_NAME%",0x00020000,'
        '"%10%\\\\millennium_base.cur,%10%\\\\cat.ani"\n'
    )
    root_inf = _inf(tmp_path / "Install.inf", line)
    opt_inf = _inf(tmp_path / "Optional" / "Instal - All with Cat.inf", line)
    files = list(tmp_path.rglob("*"))
    payload, _ = cursors.build(tmp_path, [opt_inf, root_inf, *[f for f in files if f.is_file()]], _item())
    pairs = dict(payload["entries"])
    assert pairs["Arrow"] == str(root_arrow)


def _clickgen_inf(root: Path, folder: str, size: str) -> tuple[Path, list[Path]]:
    """Inf в стиле clickgen: роли в [Wreg], файлы в той же папке."""
    body = "".join(f"{name}.cur" for name in ("Pointer", "Help", "Work", "Busy"))
    inf_text = (
        "[DefaultInstall]\nCopyFiles = Scheme.Cur\nAddReg    = Scheme.Reg,Wreg\n\n"
        "[Scheme.Reg]\n"
        'HKCU,"Control Panel\\Cursors\\Schemes","%SCHEME_NAME%",,'
        '"%10%\\%CUR_DIR%\\%pointer%,%10%\\%CUR_DIR%\\%help%"\n\n'
        "[Wreg]\n"
        'HKCU,"Control Panel\\Cursors",Arrow,0x00020000,"%10%\\%CUR_DIR%\\pointer.cur"\n'
        'HKCU,"Control Panel\\Cursors",Help,0x00020000,"%10%\\%CUR_DIR%\\help.cur"\n'
        'HKCU,"Control Panel\\Cursors",AppStarting,0x00020000,"%10%\\%CUR_DIR%\\work.cur"\n'
        'HKCU,"Control Panel\\Cursors",Wait,0x00020000,"%10%\\%CUR_DIR%\\busy.cur"\n\n'
        "[Scheme.Cur]\n" + body + "\n\n"
        f'[Strings]\nCUR_DIR = "Cursors\\Set-{size}"\nSCHEME_NAME = "Set-{size}"\n'
    )
    files = [_touch(root / folder / f"{n}.cur") for n in ("Pointer", "Help", "Work", "Busy")]
    return (_inf(root / folder / "install.inf", inf_text), files)


def test_regular_size_variant_wins_over_extra_large(tmp_path: Path) -> None:
    # BreezeX: 3-4 папки-варианта, у каждой свой install.inf на одной глубине.
    inf_xl, files_xl = _clickgen_inf(tmp_path, "BreezeX-Dark-Extra-Large-Windows", "Extra-Large")
    inf_l, files_l = _clickgen_inf(tmp_path, "BreezeX-Dark-Large-Windows", "Large")
    inf_r, files_r = _clickgen_inf(tmp_path, "BreezeX-Dark-Regular-Windows", "Regular")
    files = [inf_xl, *files_xl, inf_l, *files_l, inf_r, *files_r]
    payload, warnings = cursors.build(tmp_path, files, _item())
    pairs = dict(payload["entries"])
    assert "Regular" in pairs["Arrow"]
    assert set(pairs) == {"Arrow", "Help", "AppStarting", "Wait"}
    assert any("несколько .inf" in w and "install.inf" in w for w in warnings)


def test_name_fallback_handles_multiple_words(tmp_path: Path) -> None:
    files = [
        _touch(tmp_path / "Arrow.cur"),
        _touch(tmp_path / "Busy.ani"),
        _touch(tmp_path / "Handwriting.cur"),
        _touch(tmp_path / "SizeNWSE.cur"),
        _touch(tmp_path / "Move.cur"),
    ]
    payload, warnings = cursors.build(tmp_path, files, _item())
    pairs = dict(payload["entries"])
    assert pairs["Arrow"].endswith("Arrow.cur")
    assert pairs["AppStarting"].endswith("Busy.ani")
    assert pairs["NWPen"].endswith("Handwriting.cur")
    assert pairs["SizeNWSE"].endswith("SizeNWSE.cur")
    assert pairs["SizeAll"].endswith("Move.cur")
    assert warnings  # часть ролей не покрыта


def test_duplicate_role_warns_and_keeps_first(tmp_path: Path) -> None:
    a = _touch(tmp_path / "a_arrow.cur")
    b = _touch(tmp_path / "b_arrow.cur")
    payload, warnings = cursors.build(tmp_path, [a, b], _item())
    assert len(dict(payload["entries"])) == 1
    assert any("несколько файлов" in w for w in warnings)


def test_unrecognized_names_go_to_warnings(tmp_path: Path) -> None:
    f1 = _touch(tmp_path / "1.cur")
    f2 = _touch(tmp_path / "2.cur")
    payload, warnings = cursors.build(tmp_path, [f1, f2], _item())
    assert payload == {}
    assert any("имён" in w or "имена" in w for w in warnings)


def test_inf_in_cp1251_is_readable(tmp_path: Path) -> None:
    text = """[Strings]
name = "стрелка"
[Scheme.Cur]
HKCU,"Control Panel\\Cursors","%arrow%",0x00020000,"arrow.cur"
"""
    inf = _inf(tmp_path / "ru.inf", text, encoding="cp1251")
    arrow = _touch(tmp_path / "arrow.cur")
    payload, _ = cursors.build(tmp_path, [inf, arrow], _item())
    assert dict(payload["entries"])["Arrow"].endswith("arrow.cur")


def test_utf16_inf_is_readable(tmp_path: Path) -> None:
    inf = _inf(tmp_path / "u16.inf", PER_ROLE_INF, encoding="utf-16")
    arrow = _touch(tmp_path / "arrow.cur")
    payload, _ = cursors.build(tmp_path, [inf, arrow], _item())
    assert dict(payload["entries"])["Arrow"].endswith("arrow.cur")


def test_missing_referenced_file_warns(tmp_path: Path) -> None:
    inf = _inf(tmp_path / "s.inf", PER_ROLE_INF)
    arrow = _touch(tmp_path / "arrow.cur")
    payload, warnings = cursors.build(tmp_path, [inf, arrow], _item())
    assert dict(payload["entries"])["Arrow"].endswith("arrow.cur")
    assert any("нет" in w for w in warnings)
