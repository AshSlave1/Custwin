"""HEAD-пинг источников: таймаут + 2 попытки; недоступный источник помечается
`unavailable` и ПРОПУСКАЕТСЯ (обход блокировок запрещён правилом 4).
DeviantArt — особые условия: таймаут 5 с, без агрессивных ретраев.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import httpx

from assets import strings
from core import config


@dataclass(frozen=True)
class SourceStatus:
    """Результат проверки одного источника."""

    name: str
    available: bool
    latency_ms: int
    checked_at: float
    note: str = ""


async def _probe(client: httpx.AsyncClient, url: str, timeout: float, attempts: int) -> tuple[bool, int]:
    """Одна проверка URL: HEAD; 403/404/405 от CDN тоже означает, что хост отвечает."""
    for attempt in range(attempts):
        started = time.monotonic()
        try:
            r = await client.head(url, timeout=timeout, follow_redirects=True)
            latency = int((time.monotonic() - started) * 1000)
            if r.status_code < 500:  # 403/404 от CDN всё ещё = хост отвечает
                return (True, latency)
        except (TimeoutError, httpx.HTTPError):
            pass
        if attempt + 1 < attempts:
            await asyncio.sleep(0.4 * (attempt + 1))
    return (False, -1)


async def check_sources(
    sources: dict[str, str],
    *,
    timeouts: dict[str, float] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, SourceStatus]:
    """Проверить все источники параллельно.

    sources: имя → URL для HEAD-пинга.
    timeouts: переопределение таймаута на источник (deviantart = 5 c).
    transport: подмена сети в тестах (httpx.MockTransport).
    """
    cfg = config.load().sources
    timeouts = timeouts or {}
    async with httpx.AsyncClient(
        headers={"User-Agent": f"Veneer/{strings.APP_VERSION} (availability-check)"},
        transport=transport,
    ) as client:
        async def one(name: str, url: str) -> tuple[str, SourceStatus]:
            timeout = timeouts.get(name, cfg.head_timeout_sec)
            attempts = 1 if name == "deviantart" else cfg.head_attempts
            ok, latency = await _probe(client, url, timeout, attempts)
            return name, SourceStatus(
                name=name,
                available=ok,
                latency_ms=latency,
                checked_at=time.time(),
                note="" if ok else strings.SOURCE_TIMEOUT_NOTE.format(timeout=timeout),
            )

        pairs = await asyncio.gather(*(one(n, u) for n, u in sources.items()))
    return dict(pairs)
