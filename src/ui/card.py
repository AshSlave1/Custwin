"""Карточка каталога: ленивая загрузка превью со скелетоном, бейдж совместимости
(зелёный/жёлтый/красный), hover-подъём с тенью (QPropertyAnimation).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
from PySide6.QtCore import QObject, QPointF, QPropertyAnimation, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from assets import strings
from catalog.db import CatalogDb
from catalog.models import CatalogItem
from catalog.os_target import friendly_os
from core import kernel
from core.logger import get
from packages.resolve import BUILDERS

log = get(__name__)

CARD_W = 248
PREVIEW_H = 136
#: Лимит карточек на вкладку — UI не тормозит; если записей больше, под сеткой
#: честная подпись «показаны первые N».
CARDS_PER_TAB = 200
#: Отдельная очередь для превью: не больше 4 одновременных загрузок,
#: иначе сотня карточек устраивает давку и грузит процессор.
_PREVIEW_POOL = QThreadPool()
_PREVIEW_POOL.setMaxThreadCount(4)


class _PreviewSignals(QObject):
    """Мостик: поток не может трогать окно напрямую, поэтому шлёт сигналы."""

    done = Signal(str, bytes)  # url, данные картинки
    failed = Signal(str)


#: Держим signal-объекты живыми, пока их QRunnable не завершился (иначе Qt
#: может удалить источник сигнала из-под потока при deleteLater карточки).
_LIVE_SIGNALS: set[_PreviewSignals] = set()


class PreviewRunnable(QRunnable):
    """Загрузка превью в общей очереди потоков (никаких ручных QThread)."""

    def __init__(self, url: str, signals: _PreviewSignals) -> None:
        super().__init__()
        self._url = url
        self._sig = signals

    def run(self) -> None:
        _LIVE_SIGNALS.add(self._sig)
        try:
            try:
                with httpx.Client(timeout=8, follow_redirects=True) as c:
                    r = c.get(self._url)
                    if r.status_code == 200 and r.content:
                        self._sig.done.emit(self._url, r.content)
                        return
            except httpx.HTTPError:
                pass
            self._sig.failed.emit(self._url)
        except RuntimeError:
            pass  # источник сигнала удалён при закрытии карточки — отчёт не нужен
        finally:
            _LIVE_SIGNALS.discard(self._sig)

class CardWidget(QFrame):
    """Одна карточка."""

    apply_clicked = Signal(object)

    def __init__(self, item: CatalogItem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self.setObjectName("card")
        self.setFixedSize(CARD_W, 312)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Превью: сначала скелетон (анимированный плейсхолдер), затем картинка.
        self._preview = QLabel()
        self._preview.setFixedSize(CARD_W, PREVIEW_H)
        self._preview.setObjectName("cardSkeleton")
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setText("…")
        lay.addWidget(self._preview)

        body = QFrame()
        body.setObjectName("cardBody")
        blay = QVBoxLayout(body)
        blay.setContentsMargins(12, 10, 12, 10)
        blay.setSpacing(4)

        title = QLabel(item.title)
        title.setObjectName("cardTitle")
        title.setWordWrap(False)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setToolTip(item.title)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        blay.addWidget(title)
        desc = QLabel(item.description)
        desc.setObjectName("cardDesc")
        desc.setWordWrap(True)
        desc.setMaximumHeight(34)  # две строки, остальное обрежется
        if item.description:
            blay.addWidget(desc)

        meta_text = f"{strings.CARD_AUTHOR}: {item.author or '—'}  •  {item.source}"
        if item.version:
            meta_text += f"  •  {strings.CARD_UPDATED} {item.version}"
        meta = QLabel(meta_text)
        meta.setObjectName("cardMeta")
        blay.addWidget(meta)

        badge_row = QHBoxLayout()
        badge_row.setSpacing(6)
        self._badge = QLabel(self._badge_text())
        self._badge.setObjectName(self._badge_style())
        badge_row.addWidget(self._badge)
        badge_row.addStretch(1)
        filled = max(0, min(5, round(item.rating)))
        stars = QLabel("★" * filled + "☆" * (5 - filled))
        stars.setObjectName("cardRating")
        badge_row.addWidget(stars)
        blay.addLayout(badge_row)

        apply_btn = QPushButton(strings.CARD_APPLY)
        apply_btn.setObjectName("primaryButton")
        apply_btn.clicked.connect(lambda: self.apply_clicked.emit(self))
        if not item.download_url:
            apply_btn.setEnabled(False)
            apply_btn.setToolTip(strings.CARD_NO_PACKAGE)
        elif item.category not in BUILDERS:
            apply_btn.setEnabled(False)
            apply_btn.setToolTip(strings.CARD_NO_PARSER)
        elif not kernel.KERNEL_AVAILABLE or self._verdict_level() == "deny":
            apply_btn.setEnabled(False)
            apply_btn.setToolTip(
                strings.CARD_BADGE_DENY
                if self._verdict_level() == "deny"
                else strings.HEADER_KERNEL_DOWN
            )
        blay.addWidget(apply_btn)

        lay.addWidget(body, 1)

        # Hover-подъём: тень + лёгкий сдвиг (плавная анимация, без резких перерисовок).
        self._shadow = QGraphicsDropShadowEffect(self)
        self._shadow.setBlurRadius(22)
        self._shadow.setOffset(0, 2)
        self._shadow.setColor(Qt.GlobalColor.black)
        self.setGraphicsEffect(self._shadow)
        self._anim = QPropertyAnimation(self._shadow, b"offset")
        self._anim.setDuration(150)

        if item.preview_url:
            self._start_preview_load(item.preview_url)

    # ── совместимость ───────────────────────────────────────────────────────
    def _verdict_level(self) -> str:
        """Кэш вердикта ядра (allow/warn/deny; unknown → warn по правилам)."""
        if not hasattr(self, "_verdict"):
            level, _ = kernel.check_compatibility(self.item.os_target)
            self._verdict = level
        return self._verdict

    def _badge_text(self) -> str:
        level = self._verdict_level()
        os_label = friendly_os(self.item.os_target) or strings.CARD_BADGE_UNKNOWN
        return {
            "allow": f"{strings.CARD_BADGE_OK} • {os_label}",
            "warn": f"{strings.CARD_BADGE_WARN} • {os_label}",
            "deny": f"{strings.CARD_BADGE_DENY} • {os_label}",
        }.get(level, strings.CARD_BADGE_UNKNOWN)

    def _badge_style(self) -> str:
        return {
            "allow": "badgeOk",
            "warn": "badgeWarn",
            "deny": "badgeDeny",
        }.get(self._verdict_level(), "badgeWarn")

    # ── превью ──────────────────────────────────────────────────────────────
    def _start_preview_load(self, url: str) -> None:
        self._preview_signals = _PreviewSignals()
        self._preview_signals.done.connect(self._on_preview_loaded)
        self._preview_signals.failed.connect(self._on_preview_failed)
        # Карточка может быть удалена (deleteLater) до окончания загрузки — отключаем сигналы.
        self.destroyed.connect(self._detach_preview_signals)
        _PREVIEW_POOL.start(PreviewRunnable(url, self._preview_signals))

    def _detach_preview_signals(self) -> None:
        sig = getattr(self, "_preview_signals", None)
        if sig is not None:
            sig.done.disconnect(self._on_preview_loaded)
            sig.failed.disconnect(self._on_preview_failed)

    def _on_preview_loaded(self, url: str, data: bytes) -> None:
        pix = QPixmap()
        if pix.loadFromData(data) and url == self.item.preview_url:
            self._preview.setObjectName("cardPreview")
            # Смена objectName не перекрашивает уже отполированный виджет — без
            # re-polish фон остаётся от скелетона.
            style = self._preview.style()
            if style is not None:
                style.unpolish(self._preview)
                style.polish(self._preview)
            self._preview.setPixmap(
                pix.scaled(
                    CARD_W,
                    PREVIEW_H,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def _on_preview_failed(self, _url: str) -> None:
        self._preview.setText(strings.CARD_PREVIEW_UNAVAILABLE)

    # ── hover ───────────────────────────────────────────────────────────────
    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self._anim.stop()
        self._anim.setEndValue(QPointF(0, 6))
        self._anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._anim.stop()
        self._anim.setEndValue(QPointF(0, 2))
        self._anim.start()
        super().leaveEvent(event)


class CardGrid(QScrollArea):
    """Сетка карточек вкладки + пустые состояния."""

    def __init__(
        self,
        category: str,
        db: CatalogDb,
        on_apply: Callable[[CardWidget], None],
    ) -> None:
        super().__init__()
        self._category = category
        self._db = db
        self._on_apply = on_apply
        self._search = ""
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(200)
        self._debounce.timeout.connect(self._on_debounce)
        self.setWidgetResizable(True)
        self.setObjectName("cardScroll")
        self._container = QWidget()
        self._lay = QGridLayout(self._container)
        self._lay.setSpacing(16)
        self._lay.setContentsMargins(4, 4, 4, 4)
        self.setWidget(self._container)
        self.reload()

    def set_search(self, text: str) -> None:
        """Фильтр поиска (вызывается из строки поиска вкладки)."""
        self._search = text
        self._debounce.start()

    def _on_debounce(self) -> None:
        self.reload()

    def reload(self) -> None:
        """Перечитать каталог и перестроить сетку."""
        self._clear()
        items = self._db.query(self._category, self._search)
        if not items:
            empty = QLabel(strings.EMPTY_CATALOG)
            empty.setObjectName("emptyState")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            # На всю ширину сетки: иначе пунктирная рамка сжимается в угол.
            self._lay.addWidget(empty, 0, 0, 1, 4)
            return
        cols = 4
        shown = items[:CARDS_PER_TAB]
        for i, item in enumerate(shown):
            card = CardWidget(item)
            card.apply_clicked.connect(self._on_apply)
            self._lay.addWidget(card, i // cols, i % cols)
        if len(items) > len(shown):
            hint = QLabel(strings.CARDS_LIMIT.format(shown=len(shown), total=len(items)))
            hint.setObjectName("sectionHint")
            hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row = (len(shown) + cols - 1) // cols
            self._lay.addWidget(hint, row, 0, 1, cols)

    def _clear(self) -> None:
        while self._lay.count():
            child = self._lay.takeAt(0)
            if child is None:
                break
            w = child.widget()
            if w:
                w.deleteLater()
