"""Краулеры источников. Приоритет = порядок в ALL_CRAWLERS (ТЗ, «пользователь в РФ»):
GitHub — главный и стабильный; WinCustomize; Яндекс.Диск; VK; Telegram;
7themes/форумы; DeviantArt (пониженный приоритет, таймаут 5 с); Reddit —
опционально последним и требует авторизации (не включён в автопрогон).
"""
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

__all__ = [
    "BaseCrawler",
    "ALL_CRAWLERS",
    "GitHubCrawler",
    "WinCustomizeCrawler",
    "YandexDiskCrawler",
    "VkCrawler",
    "TelegramCrawler",
    "ForumsCrawler",
    "DeviantArtCrawler",
]
