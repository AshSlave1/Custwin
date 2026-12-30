from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest

from core import config, logger


def test_get_returns_named_logger() -> None:
    assert logger.get("veneer.tests.sample").name == "veneer.tests.sample"


def test_setup_configures_file_and_console_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = logging.getLogger()
    old_level = root.level
    old_handlers = list(root.handlers)
    added: list[logging.Handler] = []
    monkeypatch.setattr(logger, "_configured", False)
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(config, "ensure_dirs", lambda: config.LOGS_DIR.mkdir(parents=True, exist_ok=True))
    try:
        logger.setup(logging.DEBUG)
        added = [h for h in root.handlers if h not in old_handlers]
        assert root.level == logging.DEBUG
        assert len(added) == 2
        file_handler = next(h for h in added if isinstance(h, RotatingFileHandler))
        console_handler = next(
            h for h in added if isinstance(h, logging.StreamHandler) and h is not file_handler
        )
        assert file_handler.baseFilename == str((config.LOGS_DIR / "veneer.log").resolve())
        assert file_handler.maxBytes == 1_000_000
        assert file_handler.backupCount == 5
        assert file_handler.encoding == "utf-8"
        assert file_handler.formatter is not None
        assert file_handler.formatter._fmt == logger._FMT
        assert console_handler.formatter is not None
        assert console_handler.formatter._fmt == logger._FMT
        logger.setup(logging.ERROR)
        assert [h for h in root.handlers if h not in old_handlers] == added
        assert root.level == logging.DEBUG
    finally:
        for handler in added:
            root.removeHandler(handler)
            handler.close()
        root.setLevel(old_level)
        monkeypatch.setattr(logger, "_configured", False)


def test_logger_masks_secrets_in_urls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """httpx пишет URL с access_token на INFO — в лог он попадать не должен."""
    assert logger.mask_secrets_text("GET https://api.vk.com/x?a=1&access_token=SECRET&v=5") == (
        "GET https://api.vk.com/x?a=1&access_token=***&v=5"
    )
    assert logger.mask_secrets_text("https://h/p?api_key=abc&x=1") == "https://h/p?api_key=***&x=1"
    assert logger.mask_secrets_text("без секретов") == "без секретов"

    root = logging.getLogger()
    old_level = root.level
    old_handlers = list(root.handlers)
    monkeypatch.setattr(logger, "_configured", False)
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(config, "ensure_dirs", lambda: config.LOGS_DIR.mkdir(parents=True, exist_ok=True))
    try:
        logger.setup(logging.INFO)
        logging.getLogger("httpx").info(
            "HTTP Request: GET https://api.vk.com/method/wall.get?access_token=SECRETVK&v=5.131"
        )
        text = (config.LOGS_DIR / "veneer.log").read_text(encoding="utf-8")
        assert "SECRETVK" not in text
        assert "access_token=***" in text
    finally:
        for handler in [h for h in root.handlers if h not in old_handlers]:
            root.removeHandler(handler)
            handler.close()
        root.setLevel(old_level)
        monkeypatch.setattr(logger, "_configured", False)
