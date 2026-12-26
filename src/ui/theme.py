"""QSS-темы (light/dark) и режим «как в системе».

Системный режим: читаем AppsUseLightTheme ЧЕРЕЗ ЯДРО (в Python нет ctypes/winreg —
это осознанно), а изменения отслеживаем опросом раз в 2 с: WM_SETTINGCHANGE без
ctypes из Python не поймать, а честный polling через ядро — допустим и дёшев.

Цвета: единый шаблон assets/qss/theme.qss с токенами @TOKEN@; значения дают
палитры из ui/palettes.py (neon/aurora/ember/graphite × light/dark + акцент).
"""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from core import kernel
from core.config import Config
from core.logger import get
from ui import palettes

log = get(__name__)

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
_TEMPLATE_PATH = ASSETS_DIR / "qss" / "theme.qss"
_TOKEN_RE = re.compile(r"@([A-Z0-9_]+)@")


def load_qss(mode: str, accent: str, palette: str | None = None) -> str:
    """Собрать QSS: шаблон + токены палитры для режима (mode: light|dark)."""
    if not _TEMPLATE_PATH.exists():
        log.warning("QSS-шаблон не найден: %s", _TEMPLATE_PATH)
        return ""
    template = _TEMPLATE_PATH.read_text(encoding="utf-8")
    values = palettes.tokens(palette, mode, accent)

    def repl(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in values:
            return values[key]
        log.warning("неизвестный токен QSS: @%s@", key)
        return match.group(0)

    return _TOKEN_RE.sub(repl, template)


def apply_theme(app: QApplication, mode: str, accent: str, palette: str | None = None) -> None:
    """Применить тему ко всему приложению (mode: light|dark)."""
    app.setStyleSheet(load_qss(mode, accent, palette))


def swatch_icon(palette_key: str, mode: str = "dark", size: int = 14) -> QIcon:
    """Круглый градиентный значок палитры для выпадающего списка."""
    pal = palettes.get(palette_key)
    dark = mode != "light"
    c1 = QColor(pal.accent_dark if dark else pal.accent_light)
    c2 = QColor(pal.accent2_dark if dark else pal.accent2_light)
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad = QLinearGradient(0, 0, size * 2, size * 2)
    grad.setColorAt(0.0, c1)
    grad.setColorAt(1.0, c2)
    p.setBrush(grad)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QRectF(1, 1, size * 2 - 2, size * 2 - 2))
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)


class SystemThemeWatcher:
    """Слежение за системным режимом (polling ядра раз в 2 с)."""

    def __init__(self, cfg: Config, on_change: Callable[[bool], None]) -> None:
        self._cfg = cfg
        self._on_change = on_change
        self._last: bool | None = None
        self._timer = QTimer()
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._poll)

    def start(self) -> None:
        """Запустить слежение (имеет смысл только в режиме «как в системе»)."""
        # Первый опрос — через нулевой таймер, чтобы не блокировать показ окна
        # синхронным вызовом ядра внутри конструктора MainWindow.
        QTimer.singleShot(0, self._poll)
        self._timer.start()

    def stop(self) -> None:
        """Остановить слежение."""
        self._timer.stop()

    def _poll(self) -> None:
        if not kernel.KERNEL_AVAILABLE:
            return
        try:
            info = kernel.get_system_info()
        except Exception as e:  # ядро может быть занято/падать — UI не роняем
            log.debug("system theme poll: %s", e)
            return
        if self._last is None:
            # Первый опрос задаёт тему на старте («как в системе» не гадаем светлой).
            log.info("Системный режим темы: %s", "светлый" if info.apps_use_light_theme else "тёмный")
            self._on_change(info.apps_use_light_theme)
        elif info.apps_use_light_theme != self._last:
            log.info("Системный режим темы изменён → переключаем UI")
            self._on_change(info.apps_use_light_theme)
        self._last = info.apps_use_light_theme

    def current_is_light(self) -> bool:
        """Текущий системный режим.

        До первого опроса — синхронный запрос к ядру (он локальный и дешёвый),
        иначе окно на старте всегда открывалось бы светлым.
        """
        if self._last is None and kernel.KERNEL_AVAILABLE:
            try:
                self._last = kernel.get_system_info().apps_use_light_theme
            except Exception as e:
                log.debug("system theme probe: %s", e)
        return bool(self._last) if self._last is not None else False


def resolve_mode(cfg_mode: str, system_is_light: bool) -> str:
    """«Как в системе» → конкретный light/dark."""
    if cfg_mode in ("light", "dark"):
        return cfg_mode
    return "light" if system_is_light else "dark"
