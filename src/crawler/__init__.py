"""Краулеры источников. Приоритет = порядок в ALL_CRAWLERS (ТЗ, «пользователь в РФ»):
GitHub — главный и стабильный; WinCustomize; Яндекс.Диск; VK; Telegram;
7themes/форумы; DeviantArt (пониженный приоритет, таймаут 5 с); Reddit —
опционально последним и требует авторизации (не включён в автопрогон).
"""
from __future__ import annotations

from typing import Any

from crawler.base import BaseCrawler
from crawler.deviantart import DeviantArtCrawler
from crawler.forums import ForumsCrawler
from crawler.github import GitHubCrawler
from crawler.telegram import TelegramCrawler
from crawler.vk import VkCrawler
from crawler.wincustomize import WinCustomizeCrawler
from crawler.yandex_disk import YandexDiskCrawler

ALL_CRAWLERS: tuple[type[BaseCrawler], ...] = (
    GitHubCrawler,
    WinCustomizeCrawler,
    YandexDiskCrawler,
    VkCrawler,
    TelegramCrawler,
    ForumsCrawler,
    DeviantArtCrawler,
)

#: Поля config.json, без которых источник не опрашивается (имя источника →
#: ключи конфига; «sources.x» — поле вложенного блока sources). В коде нет
#: ни токенов, ни адресов сообществ — только эти имена настроек.
REQUIRED_SETTINGS: dict[str, tuple[str, ...]] = {
    "vk": ("vk_group", "vk_token"),
    "telegram": ("telegram_channels",),
    "forums": ("sources.forum_sections",),
}


def _cfg_value(cfg: Any, key: str) -> Any:
    """Значение поля конфига; «sources.x» читается из вложенного блока sources."""
    if key.startswith("sources."):
        return getattr(cfg.sources, key.split(".", 1)[1])
    return getattr(cfg, key)


def missing_settings(cfg: Any) -> dict[str, tuple[str, ...]]:
    """Ненастроенные источники: имя → незаполненные поля config.json."""
    out: dict[str, tuple[str, ...]] = {}
    for name, keys in REQUIRED_SETTINGS.items():
        empty = tuple(k for k in keys if not _cfg_value(cfg, k))
        if empty:
            out[name] = empty
    return out


def build_crawlers(cfg: Any | None = None) -> list[BaseCrawler]:
    """Собрать краулеры с пользовательскими настройками из config.json.

    Каналы Telegram, сообщество и токен VK, разделы форумов и токен GitHub
    берутся только из конфига (правило 6). Источник без настроек пропускается
    прогоном и помечается недоступным с пояснением (`missing_settings`).
    """
    if cfg is None:
        from core import config as config_mod

        cfg = config_mod.load()
    sections = [(s[0], s[1]) for s in cfg.sources.forum_sections if len(s) >= 2]
    return [
        GitHubCrawler(token=cfg.github_token),
        WinCustomizeCrawler(),
        YandexDiskCrawler(),
        VkCrawler(group_domain=cfg.vk_group, access_token=cfg.vk_token),
        TelegramCrawler(channels=list(cfg.telegram_channels)),
        ForumsCrawler(section_urls=sections),
        DeviantArtCrawler(),
    ]


__all__ = [
    "BaseCrawler",
    "ALL_CRAWLERS",
    "REQUIRED_SETTINGS",
    "build_crawlers",
    "missing_settings",
    "GitHubCrawler",
    "WinCustomizeCrawler",
    "YandexDiskCrawler",
    "VkCrawler",
    "TelegramCrawler",
    "ForumsCrawler",
    "DeviantArtCrawler",
]
