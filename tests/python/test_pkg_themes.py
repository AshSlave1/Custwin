"""Парсер тем: приоритет .theme, флаг .msstyles, отказ без файлов темы."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import httpx

from catalog.models import CatalogItem
from packages.formats import themes
from packages.resolve import resolve_item


def _item(category: str = "themes") -> CatalogItem:
    return CatalogItem(
        title="Тема", category=category, source_url="u",
        download_url="https://example.invalid/theme.zip",
    )


def _theme_file(path: Path, text: str = "[VisualStyles]\r\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_theme_preferred_over_msstyles(tmp_path: Path) -> None:
    t = _theme_file(tmp_path / "Theme.VisualStyle.theme")
    m = tmp_path / "aero.msstyles"
    m.write_bytes(b"x")
    payload, warnings = themes.build(tmp_path, [m, t], _item())
    assert payload == {"path": str(t)}
    assert warnings == []


def test_theme_found_in_nested_dir(tmp_path: Path) -> None:
    deep = _theme_file(tmp_path / "pack" / "inner" / "Cool.theme")
    shallow = _theme_file(tmp_path / "Other.theme")
    payload, _ = themes.build(tmp_path, [deep, shallow], _item())
    assert payload["path"] == str(shallow)  # меньше вложенности — выигрывает


def test_multiple_themes_warn(tmp_path: Path) -> None:
    a = _theme_file(tmp_path / "a.theme")
    b = _theme_file(tmp_path / "b.theme")
    payload, warnings = themes.build(tmp_path, [b, a], _item())
    assert payload["path"] == str(a)
    assert any("файлов .theme" in w for w in warnings)


def test_only_msstyles_flagged(tmp_path: Path) -> None:
    m = tmp_path / "dark.msstyles"
    m.write_bytes(b"x")
    payload, warnings = themes.build(tmp_path, [m], _item())
    assert payload["path"] == str(m)
    assert payload["is_msstyles"] is True
    assert any(".msstyles" in w for w in warnings)


def test_themepack_is_honest_warning(tmp_path: Path) -> None:
    p = tmp_path / "pack.deskthemepack"
    p.write_bytes(b"x")
    payload, warnings = themes.build(tmp_path, [p], _item())
    assert payload == {}
    assert any("themepack" in w for w in warnings)


def test_resolve_pops_is_msstyles_from_payload(tmp_path: Path) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("style.msstyles", b"x")
    body = buf.getvalue()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body, headers={"content-length": str(len(body))})

    res = resolve_item(
        _item(), transport=httpx.MockTransport(handler), dest_root=tmp_path
    )
    assert res.is_msstyles is True
    assert "is_msstyles" not in res.payload  # служебный ключ не уходит в ядро
    assert Path(res.payload["path"]).is_file()
