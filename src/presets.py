"""Пресеты-композиции: набор «тема + курсоры + обои + звуки + иконки»,
применяемый разом через обычные `ApplyFlow` с общим откатом.

Хранилище — JSON в рабочей папке (`PRESETS_PATH`), не трогает систему.
Сборка «из текущего состояния» идёт по журналу (`journal.installed_state()`)
и подтягивает ссылки из каталога; экспорт/импорт — тем же JSON-форматом.

Откат пресета — одна операция: ядро снимает снапшот на каждый шаг `apply`
(правило 2), поэтому результат хранит группу снапшотов и откатывает их
в обратном порядке. Успешные шаги пишутся в журнал обычными записями `apply`,
так что карточки и «текущее состояние» видят их как ручные установки.
"""
from __future__ import annotations

import json
import secrets
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from assets import strings
from catalog.db import CatalogDb
from catalog.models import CATEGORIES, CatalogItem
from core import config, journal
from core import kernel as kernel_mod
from core.logger import get
from orchestrator.apply_flow import ApplyFlow, FlowError, rollback
from packages.errors import PackageError
from packages.resolve import resolve_item

log = get(__name__)

#: Файл хранилища пресетов (подменяется в тестах, как JOURNAL_PATH).
PRESETS_PATH: Path = config.BASE_DIR / "presets.json"

#: Категории, которые вообще могут войти в пресет.
PRESET_CATEGORIES: tuple[str, ...] = CATEGORIES

_ITEM_FIELDS: frozenset[str] = frozenset(CatalogItem.__dataclass_fields__)


@dataclass
class Preset:
    """Пресет: имя + список карточек каталога."""

    id: str
    name: str
    items: list[CatalogItem] = field(default_factory=list)
    description: str = ""
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "created_at": self.created_at,
            "items": [asdict(item) for item in self.items],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Preset:
        if not isinstance(raw, dict):
            raise ValueError(strings.PRESETS_IMPORT_INVALID.format(reason="ожидался объект"))
        name = str(raw.get("name", "")).strip()
        if not name:
            raise ValueError(strings.PRESETS_IMPORT_INVALID.format(reason="пустое имя"))
        items_raw = raw.get("items", [])
        if not isinstance(items_raw, list):
            raise ValueError(strings.PRESETS_IMPORT_INVALID.format(reason="items не список"))
        items: list[CatalogItem] = []
        for entry in items_raw:
            if not isinstance(entry, dict):
                continue
            category = str(entry.get("category", ""))
            title = str(entry.get("title", "")).strip()
            if category not in PRESET_CATEGORIES or not title:
                continue
            known: dict[str, Any] = {k: v for k, v in entry.items() if k in _ITEM_FIELDS and k != "id"}
            known["category"] = category
            known["title"] = title
            known.setdefault("source_url", "")
            try:
                items.append(CatalogItem(**known))
            except TypeError as e:
                log.warning("presets: пропущена карточка %s: %s", title, e)
        return cls(
            id=str(raw.get("id") or new_preset_id()),
            name=name,
            items=items,
            description=str(raw.get("description", "")),
            created_at=float(raw.get("created_at", time.time())),
        )


def new_preset_id() -> str:
    return f"p-{int(time.time())}-{secrets.token_hex(3)}"


def load_presets() -> list[Preset]:
    """Все пресеты из файла (битые записи пропускаются, файла нет — пусто)."""
    try:
        raw = json.loads(PRESETS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    out: list[Preset] = []
    for entry in raw:
        try:
            out.append(Preset.from_dict(entry))
        except ValueError as e:
            log.warning("presets: пропущена запись: %s", e)
    return out


def save_presets(presets: list[Preset]) -> None:
    PRESETS_PATH.parent.mkdir(parents=True, exist_ok=True)
    PRESETS_PATH.write_text(
        json.dumps([p.to_dict() for p in presets], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def upsert_preset(preset: Preset) -> None:
    presets = load_presets()
    for i, existing in enumerate(presets):
        if existing.id == preset.id:
            presets[i] = preset
            break
    else:
        presets.append(preset)
    save_presets(presets)


def delete_preset(preset_id: str) -> None:
    save_presets([p for p in load_presets() if p.id != preset_id])


def export_preset(preset: Preset, path: Path) -> None:
    path.write_text(
        json.dumps({"version": 1, "preset": preset.to_dict()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def import_preset(path: Path) -> Preset:
    """Прочитать пресет из файла; всегда выдаёт новый id, чтобы не затереть чужой."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ValueError(strings.PRESETS_IMPORT_INVALID.format(reason=str(e))) from e
    except ValueError as e:
        raise ValueError(strings.PRESETS_IMPORT_INVALID.format(reason="не JSON")) from e
    payload = raw.get("preset") if isinstance(raw, dict) and "preset" in raw else raw
    if not isinstance(payload, dict):
        raise ValueError(strings.PRESETS_IMPORT_INVALID.format(reason="ожидался объект"))
    preset = Preset.from_dict(payload)
    preset.id = new_preset_id()
    return preset


def preset_from_state(
    db: CatalogDb, name: str, description: str = ""
) -> tuple[Preset, list[str]]:
    """Собрать пресет из текущего состояния системы (по журналу установок).

    Возвращает пресет и список названий, которых нет в каталоге (их пропустили
    честно, а не молча).
    """
    state = journal.installed_state()
    items: list[CatalogItem] = []
    missing: list[str] = []
    for category, entry in sorted(state.items()):
        if category not in PRESET_CATEGORIES:
            continue
        found: CatalogItem | None = None
        for candidate in db.query(category=category, search=entry.title, limit=50):
            if candidate.title == entry.title:
                found = candidate
                break
        if found is None:
            missing.append(f"{entry.title} ({category})")
            continue
        items.append(found)
    return (
        Preset(id=new_preset_id(), name=name.strip() or strings.PRESETS_DEFAULT_NAME,
               items=items, description=description),
        missing,
    )


@dataclass
class PresetResult:
    """Итог применения пресета: шаги в порядке применения и их снапшоты."""

    preset_id: str
    preset_name: str
    applied: list[str] = field(default_factory=list)
    snapshots: list[tuple[str, str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class PresetError(RuntimeError):
    """Пресет применён не полностью; уже применённые шаги откатаны автоматически."""

    def __init__(self, message: str, *, applied: list[str] | None = None) -> None:
        super().__init__(message)
        self.applied = applied or []
        self.rolled_back = bool(self.applied)


def _is_msstyles(item: CatalogItem) -> bool:
    return bool(item.download_url) and item.download_url.lower().endswith(".msstyles")


def _record_preset_apply(preset: Preset, snapshots: list[tuple[str, str, str]]) -> None:
    ids = [sid for _cat, _title, sid in snapshots if sid]
    journal.write(
        journal.JournalEntry(
            ts=time.time(),
            action="preset",
            category="preset",
            title=preset.name,
            snapshot_id=ids[0] if ids else "",
            status="ok",
            details=json.dumps(
                {"items": [[cat, title, sid] for cat, title, sid in snapshots]},
                ensure_ascii=False,
            ),
        )
    )


def apply_preset(
    preset: Preset,
    kernel: Any = None,
    *,
    confirm_warn: bool = True,
    progress: Any = None,
) -> PresetResult:
    """Применить пресет по шагам через `ApplyFlow`.

    При сбое на любом элементе уже применённые откатываются в обратном
    порядке, затем поднимается `PresetError`.
    """
    if not preset.items:
        raise PresetError(strings.PRESETS_EMPTY_APPLY)

    result = PresetResult(preset_id=preset.id, preset_name=preset.name)
    total = len(preset.items)
    for index, item in enumerate(preset.items):
        if progress is not None:
            progress(strings.PRESETS_APPLYING.format(name=item.title), index, total)
        def _resolver(item: CatalogItem = item) -> Any:
            return resolve_item(item)

        flow = ApplyFlow(
            category=item.category,
            title=item.title,
            os_target=item.os_target,
            payload={},
            is_msstyles=_is_msstyles(item),
            resolver=_resolver,
        )
        try:
            flow_result = flow.run(kernel, confirm_warn=confirm_warn)
        except (FlowError, PackageError, kernel_mod.KernelUnavailable) as e:
            _rollback_snapshots(result.snapshots, kernel)
            raise PresetError(
                f"{strings.PRESETS_APPLY_FAILED}: {item.title}: {strings.kernel_message(str(e))}",
                applied=[*result.applied, item.title],
            ) from e
        except Exception as e:  # неожиданное — тоже честный откат
            log.exception("preset apply: %s", item.title)
            _rollback_snapshots(result.snapshots, kernel)
            raise PresetError(
                f"{strings.PRESETS_APPLY_FAILED}: {item.title}: {strings.kernel_message(str(e))}",
                applied=[*result.applied, item.title],
            ) from e
        result.applied.append(item.title)
        result.snapshots.append((item.category, item.title, flow_result.snapshot_id))
        for warning in flow_result.warnings:
            result.warnings.append(f"{item.title}: {strings.kernel_message(warning)}")

    if progress is not None:
        progress(strings.PRESETS_DONE_TITLE, total, total)
    _record_preset_apply(preset, result.snapshots)
    return result


def _rollback_snapshots(
    snapshots: list[tuple[str, str, str]], kernel: Any = None
) -> list[dict[str, Any]]:
    reports: list[dict[str, Any]] = []
    for category, title, snapshot_id in reversed(snapshots):
        if not snapshot_id:
            continue
        try:
            reports.append(rollback(kernel, category, title, snapshot_id))
        except Exception as e:  # откат не должен маскировать исходную ошибку
            log.exception("preset rollback")
            reports.append({"failures": [["preset", str(e)]]})
    return reports


def rollback_preset(
    snapshots: list[tuple[str, str, str]], kernel: Any = None
) -> list[dict[str, Any]]:
    """Откатить применённый пресет целиком (в обратном порядке шагов)."""
    return _rollback_snapshots(snapshots, kernel)
