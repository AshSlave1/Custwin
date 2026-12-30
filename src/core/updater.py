"""Проверка обновлений через GitHub Releases.

Здесь только чистая логика и сеть — никаких виджетов: UI вызывает
`check_latest()` / `download()` из рабочего потока. Токен берётся из
config.json (правило 6); без токена работаем с публичным лимитом API.

Правила честности:
* нет сети/API — честная ошибка, а не «обновлений нет»;
* версия сравнивается как semver, а не как строка («0.10.0» > «0.9.0»);
* установщик принимается только при совпадении SHA-256 из релиза; без
  заявленного хеша загрузка считается неуспешной.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from assets import strings

API = "https://api.github.com"
#: Каноническое имя репозитория (старое Custwin редиректит на него).
DEFAULT_REPO = "AshSlave1/Veneer"
#: Шаблон имени ассета установщика: Veneer-0.2.0-win-x64-setup.exe
ASSET_NAME_RE = re.compile(r"^Veneer-(?P<ver>\d+\.\d+\.\d+)-win-(?P<arch>x64|x86)-setup\.exe$")
#: Метка в подписи ассета — по ней и выбираем установщик, а не архив.
SETUP_SUFFIX = "-setup.exe"

_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")


class UpdateError(RuntimeError):
    """Проверка/загрузка обновления не удалась (сеть, формат, хеш)."""


@dataclass(frozen=True)
class Asset:
    """Файл релиза."""

    name: str
    url: str
    size: int = 0
    digest: str = ""  # "sha256:<hex>" или пусто


@dataclass(frozen=True)
class Release:
    """Сведения о последнем релизе."""

    tag: str
    version: str
    notes: str = ""
    page_url: str = ""
    assets: list[Asset] = field(default_factory=list)

    def setup_asset(self, arch: str = "x64") -> Asset | None:
        """Установщик под архитектуру (по имени файла), иначе None."""
        want = f"-win-{arch}{SETUP_SUFFIX}"
        for a in self.assets:
            if a.name.endswith(want) and ASSET_NAME_RE.match(a.name):
                return a
        return None


def parse_version(text: str) -> tuple[int, int, int] | None:
    """«v0.2.0» / «0.2.0-beta» / «1.10.3» → (major, minor, patch) или None."""
    m = _SEMVER_RE.match(text.strip())
    if m is None:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def is_newer(candidate: str, current: str) -> bool:
    """candidate строго новее current? Несравнимые версии — считаем «не новее»."""
    a = parse_version(candidate)
    b = parse_version(current)
    if a is None or b is None:
        return False
    return a > b


def parse_release(payload: dict[str, Any]) -> Release:
    """Ответ GitHub `/releases/latest` → Release. Битый ответ — UpdateError."""
    tag = str(payload.get("tag_name") or "").strip()
    version = tag.lstrip("v")
    if parse_version(tag) is None:
        raise UpdateError(f"у релиза неожиданный тег: {tag!r}")
    assets: list[Asset] = []
    for raw in payload.get("assets") or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "")
        url = str(raw.get("browser_download_url") or "")
        if not name or not url:
            continue
        assets.append(
            Asset(
                name=name,
                url=url,
                size=int(raw.get("size") or 0),
                digest=str(raw.get("digest") or ""),
            )
        )
    return Release(
        tag=tag,
        version=version,
        notes=str(payload.get("body") or ""),
        page_url=str(payload.get("html_url") or ""),
        assets=assets,
    )


def _headers(token: str) -> dict[str, str]:
    h = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{strings.USER_AGENT}-updater",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def check_latest(
    repo: str = DEFAULT_REPO,
    token: str = "",
    transport: httpx.BaseTransport | None = None,
    timeout: float = 10.0,
) -> Release:
    """Последний релиз с GitHub. Любая проблема — UpdateError с понятным текстом."""
    url = f"{API}/repos/{repo}/releases/latest"
    try:
        with httpx.Client(transport=transport, follow_redirects=True, timeout=timeout) as client:
            r = client.get(url, headers=_headers(token))
    except httpx.HTTPError as e:
        raise UpdateError(f"нет связи с GitHub: {e}") from e
    if r.status_code == 404:
        raise UpdateError("релизов пока нет")
    if r.status_code != 200:
        raise UpdateError(f"GitHub ответил {r.status_code}")
    try:
        payload = r.json()
    except ValueError as e:
        raise UpdateError("GitHub вернул не JSON") from e
    if not isinstance(payload, dict):
        raise UpdateError("GitHub вернул неожиданный ответ")
    return parse_release(payload)


def sha256_of(path: Path) -> str:
    """SHA-256 файла в hex (потоково: установщик ~50 МБ)."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def _expected_hex(digest: str) -> str:
    """«sha256:AB…» → «ab…»; неподдерживаемый формат — пустая строка."""
    algo, _, value = digest.partition(":")
    if algo.lower() != "sha256" or not value:
        return ""
    return value.strip().lower()


def download(
    asset: Asset,
    dest: Path,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 60.0,
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    """Скачать установщик и проверить SHA-256.

    progress(done_bytes, total_bytes) — необязательный колбэк.
    Несовпадение хеша или отсутствие хеша в релизе → UpdateError, файл удаляется.
    """
    expected = _expected_hex(asset.digest)
    if not expected:
        raise UpdateError("в релизе не указан SHA-256 установщика — загрузка отклонена")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    done = 0
    h = hashlib.sha256()
    try:
        with httpx.Client(transport=transport, follow_redirects=True, timeout=timeout) as client:
            with client.stream("GET", asset.url) as r:
                if r.status_code != 200:
                    raise UpdateError(f"загрузка не удалась: HTTP {r.status_code}")
                total = int(r.headers.get("Content-Length") or asset.size or 0)
                with tmp.open("wb") as f:
                    for chunk in r.iter_bytes(1024 * 256):
                        f.write(chunk)
                        h.update(chunk)
                        done += len(chunk)
                        if progress is not None:
                            progress(done, total)
    except httpx.HTTPError as e:
        tmp.unlink(missing_ok=True)
        raise UpdateError(f"загрузка прервана: {e}") from e
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise UpdateError(f"не удалось записать файл: {e}") from e
    actual = h.hexdigest()
    if actual != expected:
        tmp.unlink(missing_ok=True)
        raise UpdateError("SHA-256 не совпал с заявленным в релизе — файл отклонён")
    tmp.replace(dest)
    return dest
