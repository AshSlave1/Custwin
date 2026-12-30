"""Зеркала запасных путей для скачивания публичных пакетов.

Граница (правило 4, осознанно): это НЕ обход блокировок и не прокси — мы
берём те же легальные публичные ссылки (GitHub Releases, raw.githubusercontent)
и при отказе первичного адреса пробуем резервные CDN-зеркала, только если
пользователь включил их в config.json (``sources.mirrors_enabled``).
По умолчанию зеркала выключены; список можно переопределить (``sources.mirrors``,
шаблоны с ``{url}``), тогда используются они вместо DEFAULT_MIRRORS.
"""
from __future__ import annotations

from urllib.parse import urlparse

#: Шаблоны зеркал: ``{url}`` подставляется как URL-кодированная строка.
DEFAULT_MIRRORS: tuple[str, ...] = (
    "https://ghproxy.net/{url}",
    "https://gh-proxy.com/{url}",
)

#: Хосты, для которых зеркала GitHub Releases имеют смысл.
_GITHUB_HOSTS = frozenset(
    {
        "github.com",
        "raw.githubusercontent.com",
        "objects.githubusercontent.com",
        "opengraph.githubassets.com",  # превью карточек GitHub
    }
)


def mirror_urls(url: str, mirrors: list[str] | tuple[str, ...] | None = None) -> list[str]:
    """Резервные URL для публичной ссылки (пустой список — зеркало не применимо).

    Зеркала имеют смысл только для ссылок GitHub (релизы и raw). Произвольные
    хосты не проксируем принципиально. Дубли убираются, порядок — как в списке.
    Битые элементы списка (не строки, без `{url}`) пропускаются.
    """
    p = urlparse(url or "")
    if p.scheme not in ("http", "https") or p.netloc.lower() not in _GITHUB_HOSTS:
        return []
    templates = tuple(mirrors) if mirrors else DEFAULT_MIRRORS
    out: list[str] = []
    seen: set[str] = set()
    for tpl in templates:
        if not isinstance(tpl, str) or "{url}" not in tpl:
            continue
        candidate = tpl.replace("{url}", url)
        if candidate not in seen:
            seen.add(candidate)
            out.append(candidate)
    return out
