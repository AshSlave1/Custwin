"""GitHub: ссылка на файл пакета — релиз (ассеты) → README → пусто.

Сеть подменяется httpx.MockTransport; реальные запросы не делаются.
"""
from __future__ import annotations

import asyncio
import json

import httpx
from conftest import FIXTURES  # type: ignore[import-not-found]

from crawler.github import (
    GitHubCrawler,
    first_package_link,
    parse_atom_latest_tag,
    parse_branches_json,
    parse_expanded_assets_html,
    parse_release_json,
    parse_search_json,
    pick_asset,
)

SEARCH_ONE = json.dumps(
    {
        "items": [
            {
                "full_name": "example/fluent-dark",
                "name": "fluent-dark",
                "description": "Dark theme for Windows 10 22H2",
                "stargazers_count": 400,
                "html_url": "https://github.com/example/fluent-dark",
                "default_branch": "main",
                "pushed_at": "2026-01-01T00:00:00Z",
            }
        ]
    }
)
README_TEXT = "Скачать: https://github.com/example/fluent-dark/releases/download/v2.1/FluentDark-22H2.zip"


def _release_json() -> str:
    return (FIXTURES / "github_release.json").read_text(encoding="utf-8")


ATOM_TEXT = (FIXTURES / "github_atom.xml").read_text(encoding="utf-8")
ATOM_EMPTY = "<feed xmlns=\"http://www.w3.org/2005/Atom\"><title>No releases</title></feed>"
EXPANDED_TEXT = (FIXTURES / "github_expanded_assets.html").read_text(encoding="utf-8")


def _router(routes: dict[str, httpx.Response], calls: list[str]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        for prefix, resp in routes.items():
            if url.startswith(prefix):
                return resp
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def _fetch(routes: dict[str, httpx.Response], calls: list[str]) -> list:
    crawler = GitHubCrawler(token="")

    async def run() -> list:
        async with httpx.AsyncClient(transport=_router(routes, calls)) as client:
            return await crawler.fetch_items(client)

    return asyncio.run(run())


# ── чистые парсеры ────────────────────────────────────────────────────────────
def test_parse_release_picks_windows_zip_not_src_or_preview() -> None:
    url = parse_release_json(_release_json(), "themes")
    assert url.endswith("/FluentDark-22H2.zip")


def test_parse_release_broken_or_empty_is_safe() -> None:
    assert parse_release_json("не json", "themes") == ""
    assert parse_release_json("{}", "themes") == ""
    assert parse_release_json('{"assets": []}', "themes") == ""
    assert parse_release_json('{"assets": [{"name": "readme.txt"}]}', "themes") == ""


def test_pick_asset_zip_beats_single_file_and_src_loses() -> None:
    assets = [
        {"name": "Cursor-Set-src.zip", "browser_download_url": "https://x/src.zip"},
        {"name": "Mojave.cur", "browser_download_url": "https://x/Mojave.cur"},
        {"name": "Mojave-Cursors-Win.zip", "browser_download_url": "https://x/mojave.zip"},
    ]
    assert pick_asset(assets, "cursors") == "https://x/mojave.zip"
    # без «нормального» zip остаётся одиночный .cur
    assert pick_asset(assets[:2], "cursors") == "https://x/Mojave.cur"


def test_pick_asset_prefers_x64_over_arm_and_debug() -> None:
    assets = [
        {"name": "NabyScape-win-arm64-Portable.zip", "browser_download_url": "https://x/arm.zip"},
        {"name": "WinPaletter-DEBUG.zip", "browser_download_url": "https://x/debug.zip"},
        {"name": "NabyScape-win-x64-Portable.zip", "browser_download_url": "https://x/x64.zip"},
    ]
    assert pick_asset(assets, "themes") == "https://x/x64.zip"
    # если кроме мусора ничего нет — всё равно возвращаем файл, а не пустоту
    assert pick_asset(assets[:2], "themes") in {"https://x/arm.zip", "https://x/debug.zip"}


def test_pick_asset_wrong_extension_ignored() -> None:
    assets = [{"name": "photo.png", "browser_download_url": "https://x/photo.png"}]
    assert pick_asset(assets, "sounds") == ""
    assert pick_asset(assets, "wallpaper") == "https://x/photo.png"


def test_first_package_link_matches_category() -> None:
    text = (FIXTURES / "github_readme.md").read_text(encoding="utf-8")
    assert first_package_link(text, "themes") == (
        "https://github.com/example/fluent-dark/releases/download/v2.1/FluentDark-22H2.zip"
    )
    # в README нет ни одного файла, подходящего под курсоры (там .zip и .theme)
    theme_only = "Старая версия: https://example.com/files/FluentDark-legacy.theme"
    assert first_package_link(theme_only, "cursors") == ""
    assert first_package_link(theme_only, "themes") == "https://example.com/files/FluentDark-legacy.theme"
    assert first_package_link("", "themes") == ""


def test_package_link_prefers_own_repo_and_rejects_foreign() -> None:
    # чужая ссылка без имени нашего репозитория — не наше, лучше пусто
    foreign = "Шрифт: https://github.com/ryanoasis/nerd-fonts/releases/download/v3/JetBrainsMono.zip"
    assert first_package_link(foreign, "themes", "ryanoasis/windots") == ""
    # зеркало на стороннем хостинге (GitLab отдаёт 403 на архив) — тоже не наше
    mirror = "Скачать: https://gitlab.com/gboehm/Nordzy-cursors/archive/refs/heads/main.zip"
    assert first_package_link(mirror, "cursors", "gboehm/nordzy-cursors") == ""
    # своя ссылка принимается
    own = (
        "https://github.com/user/mojave/releases/download/v1/Mojave-Cursors.zip\n"
        "https://github.com/other/lib/releases/download/v1/lib.zip"
    )
    assert first_package_link(own, "cursors", "user/mojave") == (
        "https://github.com/user/mojave/releases/download/v1/Mojave-Cursors.zip"
    )


def test_package_link_blob_converted_to_raw_and_discord_skipped() -> None:
    text = (
        "[тема](https://github.com/user/dark/blob/main/theme/dark.theme)\n"
        "https://github.com/user/dark/blob/main/discord/dark.theme\n"
    )
    assert first_package_link(text, "themes", "user/dark") == (
        "https://raw.githubusercontent.com/user/dark/main/theme/dark.theme"
    )
    only_discord = "https://github.com/user/dark/blob/main/discord/dark.theme"
    assert first_package_link(only_discord, "themes", "user/dark") == ""


def test_search_json_leaves_download_url_empty() -> None:
    items = parse_search_json(SEARCH_ONE, "themes")
    assert len(items) == 1 and items[0].download_url == ""


def test_parse_branches_json() -> None:
    assert parse_branches_json(SEARCH_ONE) == {
        "https://github.com/example/fluent-dark": ("example/fluent-dark", "main")
    }
    assert parse_branches_json("не json") == {}


# ── обогащение через сеть (MockTransport) ─────────────────────────────────────
def test_fetch_uses_release_asset_and_skips_readme() -> None:
    calls: list[str] = []
    routes = {
        "https://api.github.com/search/repositories": httpx.Response(200, text=SEARCH_ONE),
        "https://api.github.com/repos/example/fluent-dark/releases/latest": httpx.Response(
            200, text=_release_json()
        ),
    }
    items = _fetch(routes, calls)
    assert len(items) == 1
    assert items[0].download_url.endswith("/FluentDark-22H2.zip")
    assert not any("raw.githubusercontent.com" in c for c in calls)


def test_fetch_falls_back_to_readme_when_no_release() -> None:
    calls: list[str] = []
    routes = {
        "https://api.github.com/search/repositories": httpx.Response(200, text=SEARCH_ONE),
        "https://raw.githubusercontent.com/example/fluent-dark/main/README.md": httpx.Response(
            200, text=README_TEXT
        ),
    }
    items = _fetch(routes, calls)
    assert items[0].download_url.endswith("FluentDark-22H2.zip")
    assert any("releases/latest" in c for c in calls)  # 404 — норма, ушли в README


def test_fetch_never_leaves_readme_url_as_package() -> None:
    calls: list[str] = []
    routes = {
        "https://api.github.com/search/repositories": httpx.Response(200, text=SEARCH_ONE),
        "https://raw.githubusercontent.com/example/fluent-dark/main/README.md": httpx.Response(
            200, text="Просто текст без ссылок"
        ),
    }
    items = _fetch(routes, calls)
    assert items[0].download_url == ""


def test_rate_limit_stops_release_queries_but_readme_still_works() -> None:
    calls: list[str] = []
    routes = {
        "https://api.github.com/search/repositories": httpx.Response(200, text=SEARCH_ONE),
        "https://api.github.com/repos/example/fluent-dark/releases/latest": httpx.Response(
            403, text='{"message": "API rate limit exceeded"}'
        ),
        "https://raw.githubusercontent.com/example/fluent-dark/main/README.md": httpx.Response(
            200, text=README_TEXT
        ),
    }
    crawler = GitHubCrawler(token="")

    async def run() -> tuple[str, bool, list[str]]:
        from crawler.github import _ApiState

        state = _ApiState()
        async with httpx.AsyncClient(transport=_router(routes, calls)) as client:
            url = await crawler._package_url(
                client, "example/fluent-dark", "main", "themes", state
            )
            return url, state.blocked, list(calls)

    url, blocked, reqs = asyncio.run(run())
    assert blocked
    assert url.endswith("FluentDark-22H2.zip")  # README-фолбэк сработал
    release_calls = [c for c in reqs if "releases/latest" in c]
    assert len(release_calls) == 1


def test_blocked_state_skips_release_endpoint() -> None:
    calls: list[str] = []
    routes = {
        "https://raw.githubusercontent.com/example/fluent-dark/main/README.md": httpx.Response(
            200, text=README_TEXT
        ),
    }
    crawler = GitHubCrawler(token="")

    async def run() -> str:
        from crawler.github import _ApiState

        async with httpx.AsyncClient(transport=_router(routes, calls)) as client:
            return await crawler._package_url(
                client, "example/fluent-dark", "main", "themes", _ApiState(blocked=True)
            )

    assert asyncio.run(run()).endswith("FluentDark-22H2.zip")
    assert all("api.github.com" not in c for c in calls)


def test_atom_path_gives_release_asset_without_api() -> None:
    calls: list[str] = []
    routes = {
        "https://api.github.com/search/repositories": httpx.Response(200, text=SEARCH_ONE),
        "https://github.com/example/fluent-dark/releases.atom": httpx.Response(200, text=ATOM_TEXT),
        "https://github.com/example/fluent-dark/releases/expanded_assets/v2.1": httpx.Response(
            200, text=EXPANDED_TEXT
        ),
    }
    items = _fetch(routes, calls)
    assert items[0].download_url == (
        "https://github.com/example/fluent-dark/releases/download/v2.1/FluentDark-22H2.zip"
    )
    assert not any("api.github.com/repos" in c for c in calls)
    assert not any("raw.githubusercontent.com" in c for c in calls)


def test_atom_without_matching_asset_falls_back_to_readme() -> None:
    calls: list[str] = []
    routes = {
        "https://api.github.com/search/repositories": httpx.Response(200, text=SEARCH_ONE),
        "https://github.com/example/fluent-dark/releases.atom": httpx.Response(200, text=ATOM_TEXT),
        "https://github.com/example/fluent-dark/releases/expanded_assets/v2.1": httpx.Response(
            200, text='<a href="/example/fluent-dark/releases/download/v2.1/Setup.exe">x</a>'
        ),
        "https://raw.githubusercontent.com/example/fluent-dark/main/README.md": httpx.Response(
            200, text=README_TEXT
        ),
    }
    items = _fetch(routes, calls)
    assert items[0].download_url.endswith("FluentDark-22H2.zip")
    assert not any("api.github.com/repos" in c for c in calls)  # HTML-путь разобран — API не нужен


def test_atom_empty_feed_means_no_releases_and_no_api_call() -> None:
    calls: list[str] = []
    routes = {
        "https://api.github.com/search/repositories": httpx.Response(200, text=SEARCH_ONE),
        "https://github.com/example/fluent-dark/releases.atom": httpx.Response(200, text=ATOM_EMPTY),
    }
    items = _fetch(routes, calls)
    assert items[0].download_url == ""
    assert not any("api.github.com/repos" in c for c in calls)


def test_parse_atom_and_expanded_assets_pure() -> None:
    assert parse_atom_latest_tag(ATOM_TEXT) == "v2.1"
    assert parse_atom_latest_tag(ATOM_EMPTY) == ""
    assert parse_atom_latest_tag("не xml") == ""
    assets = parse_expanded_assets_html(EXPANDED_TEXT, "example/fluent-dark")
    assert [a["name"] for a in assets] == ["FluentDark-src.zip", "FluentDark-22H2.zip", "preview.png"]
    assert assets[1]["browser_download_url"] == (
        "https://github.com/example/fluent-dark/releases/download/v2.1/FluentDark-22H2.zip"
    )
    assert pick_asset(assets, "themes") == assets[1]["browser_download_url"]
    # чужие ссылки в разметке игнорируются
    foreign = '<a href="/other/repo/releases/download/v1/x.zip">x</a>'
    assert parse_expanded_assets_html(foreign, "example/fluent-dark") == []


def test_same_repo_in_two_topics_appears_once() -> None:
    calls: list[str] = []
    routes = {
        "https://api.github.com/search/repositories": httpx.Response(200, text=SEARCH_ONE),
        "https://api.github.com/repos/example/fluent-dark/releases/latest": httpx.Response(
            200, text=_release_json()
        ),
    }
    items = _fetch(routes, calls)
    assert len(items) == 1
