"""Иконки: найти `.ip`-набор (INI-формат IconPackager) → payload для ядра.

Ядро применяет только записи, ведущие к существующим `.lnk`-ярлыкам (COM
IShellLink), остальные честно помечает «пропущено». Поэтому парсер заранее
отбрасывает небезопасные/неприменимые записи и считает, сколько реально
применится:

- ни одного применимого `.lnk` → формулируем честный отказ текстом (пустой
  payload → PackageError), а не «успех с нулём шагов»;
- одиночные `.ico` без `.ip` — тоже честный отказ: ярлык-цель в пакете
  не указан, угадывать его за пользователя нельзя.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from catalog.models import CatalogItem

_DECODE_ENCODINGS = ("utf-8-sig", "cp1251", "latin-1")


def read_text(path: Path) -> str:
    """Прочитать `.ip` в разумной кодировке (обычно ASCII/ANSI, бывает UTF-8 BOM)."""
    raw = path.read_bytes()
    for enc in _DECODE_ENCODINGS:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def parse_ip(text: str) -> list[dict[str, Any]]:
    """Разобрать `.ip` в список записей {target, icon, index}.

    Повторяет формат ядра (core/src/applier/icons.rs::parse_icon_pack):
    секция = имя, ключи `target`/`file`, `icon`, `offset`/`index`.
    """
    entries: list[dict[str, Any]] = []
    target: str | None = None
    icon: str | None = None
    index = 0

    def flush() -> None:
        nonlocal target, icon, index
        if target is not None and icon is not None:
            entries.append({"target": target, "icon": icon, "index": index})
        target, icon, index = None, None, 0

    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("["):
            flush()
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"')
        match key.strip().lower():
            case "target" | "file":
                target = value
            case "icon":
                icon = value
            case "offset" | "index":
                try:
                    index = int(value)
                except ValueError:
                    index = 0
    flush()
    return entries


def _is_safe_relative(rel: str) -> bool:
    """Путь должен оставаться внутри каталога пакета (как проверка в ядре)."""
    if not rel or ":" in rel:
        return False
    norm = rel.replace("\\", "/")
    if norm.startswith("/"):
        return False
    return ".." not in [part for part in norm.split("/") if part]


def _resolve_entry(source_dir: Path, entry: dict[str, Any]) -> tuple[str | None, str]:
    """Проверить запись: (причина отказа | None, пояснение)."""
    target, icon = entry["target"], entry["icon"]
    if not _is_safe_relative(target) or not _is_safe_relative(icon):
        return ("небезопасный путь", f"{target} → {icon}")
    target_path = source_dir / target.replace("\\", "/")
    if target_path.suffix.lower() != ".lnk":
        return ("цель не .lnk", target)
    if not target_path.is_file():
        return ("ярлык-цель отсутствует в пакете", target)
    icon_path = source_dir / icon.replace("\\", "/")
    if not icon_path.is_file():
        return ("файл иконки отсутствует в пакете", icon)
    return (None, "")


def build(source_dir: Path, files: list[Path], item: CatalogItem) -> tuple[dict[str, Any], list[str]]:
    """Выбрать `.ip`-набор из пакета и проверить его записи."""
    warnings: list[str] = []
    ips = sorted(
        (f for f in files if f.suffix.lower() == ".ip"),
        key=lambda p: (len(p.parts), p.name.lower()),
    )

    best: tuple[Path, list[dict[str, Any]], list[str]] | None = None
    for ip in ips:
        parsed = parse_ip(read_text(ip))
        applicable: list[dict[str, Any]] = []
        skipped: list[str] = []
        for entry in parsed:
            # База та же, что берёт ядро: каталог самого .ip-файла.
            reason, detail = _resolve_entry(ip.parent, entry)
            if reason is None:
                applicable.append(entry)
            else:
                skipped.append(f"{reason}: {detail}")
        if skipped:
            warnings.append(f"в «{ip.name}» пропущено записей: {len(skipped)} ({'; '.join(skipped[:4])})")
        if best is None or len(applicable) > len(best[1]):
            best = (ip, applicable, skipped)
    if best is not None and best[1]:
        return ({"path": str(best[0])}, warnings)

    if best is not None:
        warnings.append(
            f"набор «{best[0].name}» не содержит ни одного применимого ярлыка .lnk — применять нечего"
        )
    elif any(f.suffix.lower() == ".ico" for f in files):
        warnings.append(
            "в пакете есть только .ico без .ip: выбрать ярлык-цель за пользователя нельзя"
        )
    return ({}, warnings)
