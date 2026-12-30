"""Карточка каталога: ленивая загрузка превью со скелетоном, бейдж совместимости
(зелёный/жёлтый/красный), hover-подъём с тенью (QPropertyAnimation).
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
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
from core import config, journal, kernel
from core.logger import get
from downloader.mirrors import mirror_urls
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


#: Сколько файлов превью держим в локальном кэше: лишние (самые старые) удаляются.
PREVIEW_CACHE_LIMIT = 200


def preview_cache_path(url: str) -> Path:
    """Файл локального кэша превью (детерминирован по URL)."""
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
    return config.PREVIEW_CACHE_DIR / f"{digest}.img"


def read_cached_preview(url: str) -> bytes | None:
    """Прочитать превью из кэша, если оно там есть и не пустое."""
    try:
        data = preview_cache_path(url).read_bytes()
    except OSError:
        return None
    return data or None


def _prune_preview_cache() -> None:
    """Оставить в кэше не больше PREVIEW_CACHE_LIMIT самых свежих файлов."""
    try:
        entries = sorted(
            config.PREVIEW_CACHE_DIR.glob("*.img"), key=lambda p: p.stat().st_mtime
        )
    except OSError:
        return
    extra = len(entries) - PREVIEW_CACHE_LIMIT
    for path in entries[: max(extra, 0)]:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def write_cached_preview(url: str, data: bytes) -> None:
    """Положить превью в локальный кэш (ошибки записи не ломают карточку)."""
    if not data:
        return
    path = preview_cache_path(url)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError:
        return
    _prune_preview_cache()


class PreviewRunnable(QRunnable):
    """Загрузка превью в общей очереди потоков (никаких ручных QThread)."""

    def __init__(self, url: str, signals: _PreviewSignals) -> None:
        super().__init__()
        self._url = url
        self._sig = signals

    def _candidates(self) -> list[str]:
        """Оригинал, затем зеркала GitHub — только если они включены в конфиге."""
        candidates = [self._url]
        try:
            sources = config.load().sources
        except Exception:  # битый конфиг не должен ломать карточку
            return candidates
        if getattr(sources, "mirrors_enabled", False):
            candidates.extend(mirror_urls(self._url, sources.mirrors))
        return candidates

    def run(self) -> None:
        _LIVE_SIGNALS.add(self._sig)
        try:
            cached = read_cached_preview(self._url)
            if cached is not None:
                self._sig.done.emit(self._url, cached)
                return
            for candidate in self._candidates():
                try:
                    with httpx.Client(timeout=8, follow_redirects=True) as c:
                        r = c.get(candidate)
                        if r.status_code == 200 and r.content:
                            write_cached_preview(self._url, r.content)
                            self._sig.done.emit(self._url, r.content)
                            return
                except httpx.HTTPError:
                    continue
            self._sig.failed.emit(self._url)
        except RuntimeError:
            pass  # источник сигнала удалён при закрытии карточки — отчёт не нужен
        finally:
            _LIVE_SIGNALS.discard(self._sig)

class CardWidget(QFrame):
    """Одна карточка."""

    apply_clicked = Signal(object)
    remove_clicked = Signal(object)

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
        self._installed_badge = QLabel(strings.CARD_INSTALLED)
        self._installed_badge.setObjectName("badgeInstalled")
        badge_row.addWidget(self._installed_badge)
        badge_row.addStretch(1)
        filled = max(0, min(5, round(item.rating)))
        stars = QLabel("★" * filled + "☆" * (5 - filled))
        stars.setObjectName("cardRating")
        badge_row.addWidget(stars)
        blay.addLayout(badge_row)

        self._apply_btn = QPushButton(strings.CARD_APPLY)
        self._apply_btn.setObjectName("primaryButton")
        self._apply_btn.clicked.connect(lambda: self.apply_clicked.emit(self))
        if not item.download_url:
            self._apply_btn.setEnabled(False)
            self._apply_btn.setToolTip(strings.CARD_NO_PACKAGE)
        elif item.category not in BUILDERS:
            self._apply_btn.setEnabled(False)
            self._apply_btn.setToolTip(strings.CARD_NO_PARSER)
        elif not kernel.KERNEL_AVAILABLE or self._verdict_level() == "deny":
            self._apply_btn.setEnabled(False)
            self._apply_btn.setToolTip(
                strings.CARD_BADGE_DENY
                if self._verdict_level() == "deny"
                else strings.HEADER_KERNEL_DOWN
            )
        self._remove_btn = QPushButton(strings.CARD_REMOVE)
        self._remove_btn.setObjectName("dangerButton")
        self._remove_btn.clicked.connect(lambda: self.remove_clicked.emit(self))
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(6)
        btn_row.addWidget(self._apply_btn, 1)
        btn_row.addWidget(self._remove_btn, 1)
        blay.addLayout(btn_row)
        self._installed_snapshot: str | None = None
        self._removing = False
        self.refresh_state()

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

    # ── состояние установки ─────────────────────────────────────────────────
    def installed_entry(self) -> journal.JournalEntry | None:
        """Запись журнала текущей установки этой карточки (None — не установлено)."""
        if not kernel.KERNEL_AVAILABLE:
            return None
        state = journal.current_install(self.item.category)
        if state is None or state.title != self.item.title:
            return None
        return state

    def refresh_state(self) -> None:
        """Показать «установлено» + «Снять», если эта карточка сейчас стоит в системе."""
        state = self.installed_entry()
        self._installed_snapshot = state.snapshot_id if state else None
        self._installed_badge.setVisible(state is not None)
        self._remove_btn.setVisible(state is not None)
        self._apply_btn.setVisible(state is None)
        if state is not None:
            self._remove_btn.setEnabled(not self._removing)
            self._remove_btn.setToolTip(
                strings.CARD_INSTALLED_TOOLTIP.format(snapshot=state.snapshot_id)
            )
        else:
            self._apply_btn.setEnabled(self._apply_enabled())

    def set_removing(self, busy: bool) -> None:
        """Пока идёт откат — кнопку «Снять» не жмём второй раз."""
        self._removing = busy
        if busy:
            self._remove_btn.setEnabled(False)
        else:
            self.refresh_state()

    def _apply_enabled(self) -> bool:
        return bool(
            self.item.download_url
            and self.item.category in BUILDERS
            and kernel.KERNEL_AVAILABLE
            and self._verdict_level() != "deny"
        )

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
        on_remove: Callable[[CardWidget], None] | None = None,
        view: dict[str, str] | None = None,
    ) -> None:
        super().__init__()
        self._category = category
        self._db = db
        self._on_apply = on_apply
        self._on_remove = on_remove
        self._cards: list[CardWidget] = []
        self._search = ""
        #: Вид каталога (сортировка/фильтры 3.8); дефолты совпадают с Config.
        view = view or {}
        self._sort = view.get("sort", "rating")
        self._os_filter = view.get("os", "any")
        self._link_filter = view.get("link", "any")
        self._source = view.get("source", "")
        self._installed_filter = view.get("installed", "any")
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

    def set_view(
        self,
        *,
        sort: str | None = None,
        os_filter: str | None = None,
        link_filter: str | None = None,
        source: str | None = None,
        installed_filter: str | None = None,
    ) -> None:
        """Сменить сортировку/фильтры вкладки и перестроить сетку."""
        changed = False
        for attr, value in (
            ("_sort", sort),
            ("_os_filter", os_filter),
            ("_link_filter", link_filter),
            ("_source", source),
            ("_installed_filter", installed_filter),
        ):
            if value is not None and getattr(self, attr) != value:
                setattr(self, attr, value)
                changed = True
        if changed:
            self.reload()

    def has_active_filters(self) -> bool:
        """True, если включён хоть один фильтр (поиск не считается — он в строке)."""
        return (
            self._os_filter != "any"
            or self._link_filter != "any"
            or bool(self._source)
            or self._installed_filter != "any"
        )

    def refresh_states(self) -> None:
        """Перечитать статус «установлено» у всех карточек (после apply/rollback)."""
        if self._installed_filter != "any":
            # Состав сетки зависит от установленного: после apply/rollback
            # карточка должна появиться/исчезнуть согласно фильтру.
            self.reload()
            return
        for card in self._cards:
            card.refresh_state()

    def _on_debounce(self) -> None:
        self.reload()

    def reload(self) -> None:
        """Перечитать каталог и перестроить сетку."""
        self._clear()
        installed: set[tuple[str, str]] = set()
        if self._installed_filter != "any" and kernel.KERNEL_AVAILABLE:
            try:
                state = journal.installed_state()
            except Exception as e:  # битый журнал не должен ронять сетку
                log.warning("installed_state: %s", e)
                state = {}
            installed = {(cat, entry.title) for cat, entry in state.items()}
        items = self._db.query(
            self._category,
            self._search,
            sort=self._sort,
            os_filter=self._os_filter,
            link_filter=self._link_filter,
            source=self._source,
            installed_filter=self._installed_filter,
            installed=installed,
            os_family=kernel.os_family(),
        )
        if not items:
            empty = QLabel(
                strings.EMPTY_CATALOG_FILTERED
                if self._search or self.has_active_filters()
                else strings.EMPTY_CATALOG
            )
            empty.setObjectName("emptyState")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            # На всю ширину сетки: иначе пунктирная рамка сжимается в угол.
            self._lay.addWidget(empty, 0, 0, 1, 4)
            return
        cols = 4
        shown = items[:CARDS_PER_TAB]
        self._cards = []
        for i, item in enumerate(shown):
            card = CardWidget(item)
            card.apply_clicked.connect(self._on_apply)
            if self._on_remove is not None:
                card.remove_clicked.connect(self._on_remove)
            self._lay.addWidget(card, i // cols, i % cols)
            self._cards.append(card)
        if len(items) > len(shown):
            hint = QLabel(strings.CARDS_LIMIT.format(shown=len(shown), total=len(items)))
            hint.setObjectName("sectionHint")
            hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row = (len(shown) + cols - 1) // cols
            self._lay.addWidget(hint, row, 0, 1, cols)

    def _clear(self) -> None:
        self._cards = []
        while self._lay.count():
            child = self._lay.takeAt(0)
            if child is None:
                break
            w = child.widget()
            if w:
                w.deleteLater()
