"""Availability-checker: HEAD-пинг, ретраи, HTTP-коды, заметки об источниках."""
from __future__ import annotations

import asyncio

import httpx

from assets import strings
from availability.checker import _probe, check_sources


def _transport(handler) -> httpx.MockTransport:  # type: ignore[no-untyped-def]
    return httpx.MockTransport(handler)


def test_probe_ok_on_2xx_and_403_from_cdn() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ok":
            return httpx.Response(200)
        return httpx.Response(403)  # CDN отвечает — хост доступен

    transport = _transport(handler)
    async def run() -> tuple[tuple[bool, int], tuple[bool, int]]:
        async with httpx.AsyncClient(transport=transport) as client:
            return (
                await _probe(client, "https://example.test/ok", 1.0, 1),
                await _probe(client, "https://example.test/cdn", 1.0, 1),
            )

    (ok_flag, latency), (cdn_flag, cdn_latency) = asyncio.run(run())
    assert ok_flag is True and latency >= 0
    assert cdn_flag is True and cdn_latency >= 0


def test_probe_retries_and_gives_up_on_5xx() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    async def run() -> tuple[bool, int]:
        async with httpx.AsyncClient(transport=_transport(handler)) as client:
            return await _probe(client, "https://example.test/down", 1.0, 2)

    ok, latency = asyncio.run(run())
    assert ok is False and latency == -1
    assert calls == 2  # две попытки, затем честный отказ


def test_probe_connection_error_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("нет сети")

    async def run() -> tuple[bool, int]:
        async with httpx.AsyncClient(transport=_transport(handler)) as client:
            return await _probe(client, "https://example.test/x", 1.0, 1)

    assert asyncio.run(run()) == (False, -1)


def test_check_sources_reports_all_and_uses_notes(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "up.test":
            return httpx.Response(200)
        return httpx.Response(500)

    monkeypatch.setattr(strings, "SOURCE_TIMEOUT_NOTE", "timeout {timeout:.0f}s")

    async def run() -> dict[str, object]:
        return await check_sources(
            {"up": "https://up.test/", "down": "https://down.test/"},
            timeouts={"up": 5.0, "down": 7.0},
            transport=_transport(handler),
        )

    statuses = asyncio.run(run())
    assert statuses["up"].available is True
    assert statuses["up"].note == ""
    assert statuses["down"].available is False
    assert statuses["down"].latency_ms == -1
    assert "7" in statuses["down"].note  # таймаут подставляется в заметку


def test_notes_are_localised() -> None:
    strings.set_language("en")
    try:
        assert strings.SOURCE_TIMEOUT_NOTE.format(timeout=5).startswith("the source did not")
        assert strings.SOURCE_NOT_CONFIGURED.startswith("the source is not configured")
    finally:
        strings.set_language("ru")
        assert strings.SOURCE_TIMEOUT_NOTE.format(timeout=5).startswith("источник")
        assert strings.SOURCE_NOT_CONFIGURED.startswith("источник")
