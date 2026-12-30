from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from assets import strings
from catalog.models import CatalogItem


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def item(**changes: Any) -> CatalogItem:
    data: dict[str, Any] = {
        "title": "Theme",
        "category": "themes",
        "source_url": "https://example.test/theme",
        "download_url": "https://example.test/pkg.zip",
    }
    data.update(changes)
    return CatalogItem(**data)


def test_card_compatibility_badge_and_apply_gates(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication) -> None:
    from ui import card as mod

    monkeypatch.setattr(mod.kernel, "KERNEL_AVAILABLE", True)
    monkeypatch.setattr(mod.kernel, "check_compatibility", lambda *_: ("deny", "unsupported"))
    widget = mod.CardWidget(item())
    assert widget._badge_style() == "badgeDeny"
    assert strings.CARD_BADGE_DENY in widget._badge_text()
    assert not widget._apply_btn.isEnabled()
    assert widget._apply_enabled() is False

    monkeypatch.setattr(mod.kernel, "check_compatibility", lambda *_: ("allow", ""))
    allowed = mod.CardWidget(item())
    assert allowed._badge_style() == "badgeOk"
    assert allowed._apply_enabled() is True
    assert not mod.CardWidget(item(download_url=""))._apply_enabled()
    assert not mod.CardWidget(item(category="unknown"))._apply_enabled()


def test_card_unknown_verdict_falls_back_to_warning(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication) -> None:
    from ui import card as mod

    monkeypatch.setattr(mod.kernel, "check_compatibility", lambda *_: ("mystery", ""))
    widget = mod.CardWidget(item(os_target="unknown"))
    assert widget._badge_style() == "badgeWarn"
    assert strings.CARD_BADGE_UNKNOWN in widget._badge_text()


def test_card_grid_empty_search_and_limit(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    from ui import card as mod

    class Db:
        items: list[CatalogItem] = []
        query_args: tuple[str, str] | None = None

        def query(self, category: str, search: str, **_kw: Any) -> list[CatalogItem]:
            self.query_args = (category, search)
            return self.items

    db = Db()
    grid = mod.CardGrid("themes", db, lambda _: None)
    assert grid._lay.count() == 1
    assert grid._lay.itemAt(0).widget().text() == strings.EMPTY_CATALOG
    grid.set_search("forest")
    grid._debounce.stop()
    grid._on_debounce()
    assert db.query_args == ("themes", "forest")

    monkeypatch.setattr(mod, "CARDS_PER_TAB", 2)
    db.items = [item(title=f"Theme {n}", source_url=f"https://example.test/{n}") for n in range(3)]
    grid.reload()
    assert len(grid._cards) == 2
    assert any(
        isinstance(grid._lay.itemAt(i).widget(), QLabel)
        and strings.CARDS_LIMIT.split("{")[0] in grid._lay.itemAt(i).widget().text()
        for i in range(grid._lay.count())
    )
    grid.deleteLater()


def test_card_grid_view_filters_and_empty_hint(qapp: QApplication) -> None:
    from ui import card as mod

    class Db:
        items: list[CatalogItem] = []
        last: dict[str, object] | None = None

        def query(self, category: str, search: str, **kwargs: object) -> list[CatalogItem]:
            self.last = {"category": category, "search": search, **kwargs}
            return self.items

    db = Db()
    grid = mod.CardGrid("themes", db, lambda _: None)
    assert db.last is not None
    assert db.last["sort"] == "rating"
    assert db.last["os_filter"] == "any"
    assert grid.has_active_filters() is False

    grid.set_view(os_filter="win11")
    assert db.last is not None
    assert db.last["os_filter"] == "win11"
    assert grid.has_active_filters() is True
    assert grid._lay.itemAt(0).widget().text() == strings.EMPTY_CATALOG_FILTERED

    grid.set_view(os_filter="any")
    assert grid._lay.itemAt(0).widget().text() == strings.EMPTY_CATALOG

    # Неизменённое значение не перестраивает сетку повторно.
    grid.set_view(sort="rating")
    assert grid.has_active_filters() is False

    # Конструктор принимает сохранённый вид из конфига.
    grid2 = mod.CardGrid("themes", db, lambda _: None, view={"link": "with", "sort": "name"})
    assert grid2._link_filter == "with"
    assert db.last is not None and db.last["sort"] == "name"
    assert db.last["link_filter"] == "with"
    grid.deleteLater()
    grid2.deleteLater()


def test_card_grid_installed_filter_reloads_on_state_refresh(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    from core import journal
    from ui import card as mod

    class Db:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def query(self, category: str, search: str, **kwargs: object) -> list[CatalogItem]:
            self.calls.append({"category": category, **kwargs})
            return []

    entry = journal.JournalEntry(1.0, "apply", "themes", "Theme", "s-1", "ok")
    monkeypatch.setattr(mod.kernel, "KERNEL_AVAILABLE", True)
    monkeypatch.setattr(journal, "installed_state", lambda: {"themes": entry})
    monkeypatch.setattr(mod.kernel, "os_family", lambda: "win10")

    db = Db()
    grid = mod.CardGrid("themes", db, lambda _: None)
    grid.set_view(installed_filter="yes")
    assert db.calls[-1]["installed_filter"] == "yes"
    assert db.calls[-1]["installed"] == {("themes", "Theme")}

    # При фильтре по установке refresh_states перечитывает состав сетки, а не
    # только перерисовывает существующие карточки.
    before = len(db.calls)
    grid.refresh_states()
    assert len(db.calls) == before + 1
    grid.deleteLater()


def test_card_preview_runnable_emits_bytes_and_failure(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
    tmp_path: Path) -> None:
    from ui import card as mod

    monkeypatch.setattr(mod.config, "PREVIEW_CACHE_DIR", tmp_path / "preview_cache")

    class Response:
        status_code = 200
        content = b"image"

    class Client:
        def __init__(self, **_: Any) -> None: pass
        def __enter__(self) -> Client: return self
        def __exit__(self, *_: Any) -> None: pass
        def get(self, _url: str) -> Response: return Response()

    monkeypatch.setattr(mod.httpx, "Client", Client)
    signals = mod._PreviewSignals()
    done: list[tuple[str, bytes]] = []
    signals.done.connect(lambda url, data: done.append((url, data)))
    mod.PreviewRunnable("https://example.test/p.png", signals).run()
    assert done == [("https://example.test/p.png", b"image")]

    class BadClient(Client):
        def get(self, _url: str) -> Response:
            return type("BadResponse", (), {"status_code": 404, "content": b""})()

    monkeypatch.setattr(mod.httpx, "Client", BadClient)
    failed: list[str] = []
    signals = mod._PreviewSignals()
    signals.failed.connect(failed.append)
    mod.PreviewRunnable("https://example.test/missing.png", signals).run()
    assert failed == ["https://example.test/missing.png"]


def test_card_preview_uses_local_cache_without_network(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
    tmp_path: Path) -> None:
    from ui import card as mod

    monkeypatch.setattr(mod.config, "PREVIEW_CACHE_DIR", tmp_path / "preview_cache")
    url = "https://example.test/cached.png"
    mod.write_cached_preview(url, b"cached-bytes")
    assert mod.read_cached_preview(url) == b"cached-bytes"

    def boom(**_: Any) -> Any:
        raise AssertionError("сеть не должна запрашиваться при наличии кэша")

    monkeypatch.setattr(mod.httpx, "Client", boom)
    signals = mod._PreviewSignals()
    done: list[tuple[str, bytes]] = []
    signals.done.connect(lambda u, data: done.append((u, data)))
    mod.PreviewRunnable(url, signals).run()
    assert done == [(url, b"cached-bytes")]
    assert mod.read_cached_preview("https://example.test/other.png") is None


def test_preview_cache_prunes_oldest_files(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
    tmp_path: Path) -> None:
    from ui import card as mod

    monkeypatch.setattr(mod.config, "PREVIEW_CACHE_DIR", tmp_path / "preview_cache")
    monkeypatch.setattr(mod, "PREVIEW_CACHE_LIMIT", 2)
    for i in range(4):
        mod.write_cached_preview(f"https://example.test/{i}.png", f"data{i}".encode())
    left = sorted(p.name for p in (tmp_path / "preview_cache").glob("*.img"))
    assert len(left) == 2


def test_preview_falls_back_to_mirror_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    """Зеркала для превью GitHub: оригинал 404 → зеркало, только если включено."""
    from core import config
    from ui import card as mod

    monkeypatch.setattr(mod.config, "PREVIEW_CACHE_DIR", tmp_path / "preview_cache")
    url = "https://raw.githubusercontent.com/o/r/main/preview.png"
    mirror = "https://mirror.example/" + url
    seen: list[str] = []

    class Response:
        def __init__(self, code: int, body: bytes) -> None:
            self.status_code = code
            self.content = body

    class Client:
        def __init__(self, **_: Any) -> None: pass
        def __enter__(self) -> Client: return self
        def __exit__(self, *_: Any) -> None: pass
        def get(self, target: str) -> Response:
            seen.append(target)
            if target == mirror:
                return Response(200, b"mirror-bytes")
            return Response(404, b"")

    monkeypatch.setattr(mod.httpx, "Client", Client)
    cfg = config.Config(
        sources=config.SourcesConfig(mirrors_enabled=True, mirrors=["https://mirror.example/{url}"])
    )
    monkeypatch.setattr(mod.config, "load", lambda: cfg)

    signals = mod._PreviewSignals()
    done: list[tuple[str, bytes]] = []
    signals.done.connect(lambda u, data: done.append((u, data)))
    mod.PreviewRunnable(url, signals).run()
    assert seen == [url, mirror]
    assert done == [(url, b"mirror-bytes")]
    assert mod.read_cached_preview(url) == b"mirror-bytes"

    # С выключенными зеркалами в зеркало не ходим.
    seen.clear()
    monkeypatch.setattr(mod.config, "load", lambda: config.Config())
    signals = mod._PreviewSignals()
    failed: list[str] = []
    signals.failed.connect(failed.append)
    other = "https://raw.githubusercontent.com/o/r/main/other.png"
    mod.PreviewRunnable(other, signals).run()
    assert seen == [other]
    assert failed == [other]
