"""Zip-slip-защита и лимиты распаковки."""
from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest

from downloader.downloader import DownloadError, safe_extract, validate_package_contents


def _make_zip(path: Path, entries: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return path


def test_normal_zip_extracts(tmp_path: Path) -> None:
    zp = _make_zip(tmp_path / "ok.zip", {"cursors/arrow.cur": b"x", "readme.txt": b"y"})
    out = safe_extract(zp, tmp_path / "out")
    assert any(f.name == "arrow.cur" for f in out)


def test_zip_slip_dotdot_rejected(tmp_path: Path) -> None:
    zp = _make_zip(tmp_path / "evil.zip", {"../../evil.txt": b"x"})
    with pytest.raises(DownloadError, match="zip-slip"):
        safe_extract(zp, tmp_path / "out")


def test_absolute_path_rejected(tmp_path: Path) -> None:
    zp = _make_zip(tmp_path / "abs.zip", {"/etc/passwd": b"x"})
    with pytest.raises(DownloadError, match="zip-slip"):
        safe_extract(zp, tmp_path / "out")


def test_too_many_entries_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import downloader.downloader as d

    monkeypatch.setattr(d, "MAX_ENTRIES", 2)
    zp = _make_zip(tmp_path / "many.zip", {"a": b"1", "b": b"2", "c": b"3"})
    with pytest.raises(DownloadError, match="лимит"):
        safe_extract(zp, tmp_path / "out")


def test_symlink_entry_skipped_regular_files_extracted(tmp_path: Path) -> None:
    """Symlink-записи (XCursor-наборы курсоров) не создаются, архив не отклоняется."""
    import zipfile as _zipfile

    zp = tmp_path / "with_link.zip"
    with _zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("set/arrow.cur", b"x")
        link = _zipfile.ZipInfo("set/dnd-none")
        link.create_system = 3
        link.external_attr = 0xA1FF << 16  # S_IFLNK | 0777
        zf.writestr(link, b"arrow.cur")
    out = safe_extract(zp, tmp_path / "out")
    names = sorted(f.relative_to(tmp_path / "out").as_posix() for f in out)
    assert names == ["set/arrow.cur"]
    assert not (tmp_path / "out" / "set" / "dnd-none").exists()


def test_safe_filename_from_url() -> None:
    from downloader.downloader import _safe_filename

    assert _safe_filename("https://host/dir/Fluent-22H2.zip?sig=1") == "Fluent-22H2.zip"
    assert _safe_filename("https://host/%2e%2e%5cevil.zip") == "evil.zip"
    assert _safe_filename("https://host/..") == "package.bin"
    assert _safe_filename("https://host/") == "package.bin"


def test_safe_filename_prefers_filename_query_for_hash_urls() -> None:
    from downloader.downloader import _safe_filename

    url = "https://downloader.disk.yandex.ru/disk/abc123?filename=Racy%20W10.zip&disposition=attachment"
    assert _safe_filename(url) == "Racy W10.zip"


def test_actual_uncompressed_bytes_enforced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Даже если метаданные/archive stream отдают больше заявленного — лимит срабатывает."""
    import io
    import zipfile as _zipfile

    import downloader.downloader as d

    monkeypatch.setattr(d, "MAX_TOTAL_UNCOMPRESSED", 4)
    zp = _make_zip(tmp_path / "understated.zip", {"payload.bin": b"1234"})
    orig_open = _zipfile.ZipFile.open

    def open_with_more_bytes(self: _zipfile.ZipFile, name: str, *args: Any, **kwargs: Any) -> Any:
        raw = orig_open(self, name, *args, **kwargs)
        return io.BytesIO(raw.read() + b"567890")

    monkeypatch.setattr(_zipfile.ZipFile, "open", open_with_more_bytes)
    with pytest.raises(DownloadError, match="лимит"):
        d.safe_extract(zp, tmp_path / "out")


def test_content_validation() -> None:
    ok, _ = validate_package_contents([Path("x/arrow.cur")], "cursors")
    assert ok
    ok, reason = validate_package_contents([Path("x/virus.exe")], "cursors")
    assert not ok and "virus.exe" not in reason  # причина — про категорию, не про имя
    ok, _ = validate_package_contents([], "sounds")
    assert not ok
