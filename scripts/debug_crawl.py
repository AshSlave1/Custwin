"""Отладка краулеров: статусы источников + живые ошибки с traceback."""
import asyncio
import traceback

import httpx

from availability.checker import check_sources
from crawler import ALL_CRAWLERS


async def main() -> None:
    sources = {cls.name: cls.ping_url for cls in ALL_CRAWLERS}
    timeouts: dict[str, float] = {"deviantart": cfg_deviantart()}
    statuses = await check_sources(sources, timeouts=timeouts)

    print("=== СТАТУСЫ ИСТОЧНИКОВ ===")
    for name, st in statuses.items():
        print(f"{name}: available={st.available} latency={st.latency_ms} note={st.note}")

    print("\n=== ПРОБА HTML ===")
    async with httpx.AsyncClient(follow_redirects=True) as client:
        for cls in ALL_CRAWLERS:
            status = statuses.get(cls.name)
            if status is None or not status.available:
                continue
            try:
                resp = await client.get(cls.ping_url, timeout=10)
                body = resp.text
                print(f"{cls.name}: status={resp.status_code} bytes={len(body)} "
                      f"содержит html-тег={'<html' in body.lower()} "
                      f"первые 120 символов: {body[:120]!r}")
            except Exception as e:
                print(f"{cls.name}: запрос упал: {e}")

    print("\n=== КРАУЛЕРЫ ===")
    async with httpx.AsyncClient() as client:
        for cls in ALL_CRAWLERS:
            status = statuses.get(cls.name)
            if status is None or not status.available:
                print(f"{cls.name}: пропущен (unavailable)")
                continue
            try:
                items = await cls().fetch_items(client)
                print(f"{cls.name}: OK, {len(items)} карточек")
            except Exception:
                print(f"{cls.name}: УПАЛ ↓")
                traceback.print_exc()


def cfg_deviantart() -> float:
    from core import config as c
    return c.load().sources.deviantart_timeout_sec


asyncio.run(main())
