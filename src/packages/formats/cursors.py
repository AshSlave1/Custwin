r"""Курсоры: разбор пакета в пары (роль из CURSOR_ROLES, путь к .cur/.ani).

Три пути, в порядке надёжности:

1. `.inf` с построчными записями реестра — самый частый вид установщика схемы::

       [Scheme.Cur]
       HKCU,"Control Panel\Cursors","%pointer%",0x00020000,"%10%\%CUR_DIR%\%pointer%"

   Имя значения (`%pointer%` → строка из `[Strings]`) и есть роль Windows.
2. `.inf` со строкой схемы (`...\Cursors\Schemes`) — значение это пути через запятую
   в порядке ролей Windows, начиная с Arrow (так его читает сам Windows): 15 путей
   без Person — это роли Arrow..Hand. Короткий список допустим, пустое поле = роль
   не задана; длиннее 16 (clickgen/KDE-расширение) — порядок не тот, что у Windows,
   стратегия честно пропускается.
3. Имена файлов (`arrow.cur`, `busy.ani`, `hand1.cur` → роль) — когда `.inf` нет
   или он ничего не дал.

Всё нераспознанное уходит в warnings: молча выброшенных файлов нет.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from catalog.models import CatalogItem

#: Роли — строго как в ядре (core/src/applier/cursors.rs::CURSOR_ROLES).
CURSOR_ROLES: tuple[str, ...] = (
    "Arrow", "Help", "AppStarting", "Wait", "Crosshair", "IBeam", "NWPen", "No",
    "SizeNS", "SizeWE", "SizeNWSE", "SizeNESW", "SizeAll", "UpArrow", "Hand", "Person",
)

CURSOR_EXTS = frozenset({".cur", ".ani"})

#: Алиасы по нормализованному имени файла (без расширения, только a-z0-9).
NAME_ALIASES: dict[str, str] = {
    "arrow": "Arrow", "normal": "Arrow", "pointer": "Arrow", "default": "Arrow",
    "arrowup": "Arrow", "select": "Arrow", "leftptr": "Arrow",
    "help": "Help", "helpsel": "Help", "question": "Help",
    "work": "AppStarting", "appstarting": "AppStarting", "busy": "AppStarting",
    "working": "AppStarting", "background": "AppStarting",
    "wait": "Wait", "hourglass": "Wait", "waiting": "Wait",
    "cross": "Crosshair", "crosshair": "Crosshair", "precision": "Crosshair",
    "ibeam": "IBeam", "text": "IBeam", "beam": "IBeam",
    "pen": "NWPen", "nwpen": "NWPen", "handwriting": "NWPen", "pencil": "NWPen",
    "no": "No", "unavailable": "No", "unavailiable": "No", "nodrop": "No", "notallowed": "No",
    "unavail": "No",
    "sizens": "SizeNS", "ns": "SizeNS", "vertsize": "SizeNS", "updown": "SizeNS",
    "vertical": "SizeNS", "vert": "SizeNS",
    "sizewe": "SizeWE", "we": "SizeWE", "horsize": "SizeWE", "leftright": "SizeWE",
    "horizontal": "SizeWE", "horz": "SizeWE",
    "sizenwse": "SizeNWSE", "nwse": "SizeNWSE", "dgn1": "SizeNWSE", "diag1": "SizeNWSE",
    "sizenesw": "SizeNESW", "nesw": "SizeNESW", "dgn2": "SizeNESW", "diag2": "SizeNESW",
    "sizeall": "SizeAll", "move": "SizeAll", "fleur": "SizeAll",
    "uparrow": "UpArrow", "alternate": "UpArrow",
    "hand": "Hand", "link": "Hand", "point": "Hand", "grab": "Hand",
    "person": "Person", "pin": "Person", "location": "Person",
}

_INF_ENCODINGS = ("utf-8-sig", "utf-16", "cp1251", "latin-1")


def normalize(text: str) -> str:
    """Имя → только строчные латинские буквы и цифры (для таблицы алиасов)."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def read_text_any(path: Path) -> str:
    """Прочитать текстовый файл в разумной кодировке (INF бывают cp1251/UTF-16)."""
    raw = path.read_bytes()
    for enc in _INF_ENCODINGS:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def parse_inf(text: str) -> dict[str, list[str]]:
    """Секции INF → строки (комментарии `;` и пустые строки отброшены)."""
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1].strip().lower(), [])
            continue
        if current is not None:
            current.append(line)
    return sections


def csv_fields(line: str) -> list[str]:
    """Поля строки реестра в INF: запятые вне кавычек, кавычки снимаются."""
    fields: list[str] = []
    buf: list[str] = []
    quoted = False
    for ch in line:
        if ch == '"':
            quoted = not quoted
            continue
        if ch == "," and not quoted:
            fields.append("".join(buf).strip())
            buf = []
            continue
        buf.append(ch)
    fields.append("".join(buf).strip())
    return fields


def _pairs(lines: list[str]) -> dict[str, str]:
    """Пары `ключ = значение` секции (ключ в нижнем регистре)."""
    out: dict[str, str] = {}
    for line in lines:
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip().strip('"').lower()] = value.strip().strip('"')
    return out


def _expand(value: str, strings: dict[str, str], depth: int = 0) -> str:
    """Раскрыть `%имя%` из `[Strings]` (с защитой от циклов)."""
    if depth > 3:
        return value

    def repl(m: re.Match[str]) -> str:
        key = m.group(1).lower()
        if key in strings and strings[key] != value:
            return _expand(strings[key].strip().strip('"'), strings, depth + 1)
        return m.group(0)

    return re.sub(r"%([^%]+)%", repl, value)


def _basename(path_text: str) -> str:
    """Имя файла из строки реестра (разделители в любую сторону)."""
    return path_text.replace("/", "\\").rsplit("\\", 1)[-1].strip().strip('"').lower()


def _index_by_name(files: list[Path], prefer_dir: Path | None = None) -> dict[str, Path]:
    """Индекс «имя файла в нижнем регистре» → путь (первый встреченный).

    Файлы из каталога самого .inf идут первыми: в архивах бывает несколько
    вариантов схемы (Regular/Large/Extra-Large, Cat/Effect) — смешивать нельзя.
    """
    if prefer_dir is None:
        ordered = list(files)
    else:
        ordered = [f for f in files if f.parent == prefer_dir] + [
            f for f in files if f.parent != prefer_dir
        ]
    index: dict[str, Path] = {}
    for f in ordered:
        if f.suffix.lower() in CURSOR_EXTS:
            index.setdefault(f.name.lower(), f)
    return index


def _depth(path: Path, root: Path) -> int:
    """Глубина файла относительно корня пакета (для выбора основного .inf)."""
    try:
        return len(path.relative_to(root).parts)
    except ValueError:
        return len(path.parts)


_ROLE_BY_LOWER = {r.lower(): r for r in CURSOR_ROLES}


def _role_of(value_name: str, strings: dict[str, str]) -> str | None:
    """Имя значения реестра → роль (прямое совпадение или через [Strings])."""
    direct = _ROLE_BY_LOWER.get(value_name.strip().lower())
    if direct is not None:
        return direct
    expanded = _expand(value_name, strings)
    if expanded != value_name:
        return _ROLE_BY_LOWER.get(expanded.strip().lower())
    return None


def _per_role_lines(
    sections: dict[str, list[str]], files_by_name: dict[str, Path]
) -> tuple[list[tuple[str, Path]], list[str]]:
    """Строки `HKCU,"Control Panel\\Cursors","<роль>",...,"<файл>"`."""
    strings = _pairs(sections.get("strings", []))
    found: dict[str, Path] = {}
    warnings: list[str] = []
    for lines in sections.values():
        for line in lines:
            if "," not in line:
                continue  # простые пары Role=file разбирает _inf_pairs
            fields = csv_fields(line)
            if len(fields) < 5:
                continue
            key = fields[1].lower()
            if "control panel\\cursors" not in key or key.endswith("schemes"):
                continue
            role = _role_of(fields[2], strings)
            if role is None:
                continue
            path = files_by_name.get(_basename(_expand(fields[-1], strings)))
            if path is None:
                warnings.append(
                    f"в .inf роль {role} ссылается на «{fields[-1]}», но такого файла нет"
                )
                continue
            found.setdefault(role, path)
    ordered = [(role, found[role]) for role in CURSOR_ROLES if role in found]
    return (ordered, warnings)


def _scheme_line(
    sections: dict[str, list[str]], files_by_name: dict[str, Path]
) -> tuple[list[tuple[str, Path]], list[str]]:
    """Строка `...\\Cursors\\Schemes` — значение это пути через запятую в порядке ролей Windows.

    Позиция = роль от Arrow (так читает значение сам Windows): поле 0 → Arrow,
    поле 1 → Help, …, поле 15 → Person. Пустое поле — роль не задана. Короткий
    список (например 15 путей без Person, как в Blue Archive) — это первые N ролей.
    Больше 16 полей — расширенный список clickgen/KDE, его порядок с Windows не
    совпадает → стратегия честно пропускается (роли возьмутся из другим способом).
    """
    strings = _pairs(sections.get("strings", []))
    for lines in sections.values():
        for line in lines:
            if "schemes" not in line.lower():
                continue
            fields = csv_fields(line)
            if not fields:
                continue
            # Значение — последнее поле ("путь1,путь2,…") после имени значения реестра.
            raw_paths = [p.strip() for p in _expand(fields[-1], strings).split(",")]
            if len(raw_paths) > len(CURSOR_ROLES):
                continue
            entries: list[tuple[str, Path]] = []
            missing: list[str] = []
            for role, raw in zip(CURSOR_ROLES, raw_paths, strict=False):
                if not raw:
                    continue
                path = files_by_name.get(_basename(raw))
                if path is None:
                    missing.append(role)
                    continue
                entries.append((role, path))
            if entries:
                warnings = (
                    ["в схеме .inf не нашлись файлы для ролей: " + ", ".join(missing)]
                    if missing
                    else []
                )
                return (entries, warnings)
    return ([], [])


def _inf_pairs(
    sections: dict[str, list[str]], files_by_name: dict[str, Path]
) -> tuple[list[tuple[str, Path]], list[str]]:
    """Простые пары `Role=file.cur` в любой секции .inf."""
    warnings: list[str] = []
    entries: list[tuple[str, Path]] = []
    for name, lines in sections.items():
        if name == "strings":
            continue
        for key, value in _pairs(lines).items():
            role = _ROLE_BY_LOWER.get(normalize(key))
            if role is None:
                continue
            path = files_by_name.get(_basename(value))
            if path is None:
                warnings.append(f"в .inf указан «{value}», но такого файла в пакете нет")
                continue
            entries.append((role, path))
    return (entries, warnings)


def _role_for_stem(stem: str) -> str | None:
    """Роль по имени файла: точное совпадение, без хвостовых цифр, по словам."""
    whole = normalize(stem)
    if whole in NAME_ALIASES:
        return NAME_ALIASES[whole]
    trimmed = whole.rstrip("0123456789")
    if trimmed in NAME_ALIASES:
        return NAME_ALIASES[trimmed]
    words = [w for w in re.split(r"[^a-z0-9]+", stem.lower()) if w]
    for word in reversed(words):
        for candidate in (word, word.rstrip("0123456789")):
            if candidate in NAME_ALIASES:
                return NAME_ALIASES[candidate]
    return None


def _name_entries(files: list[Path]) -> tuple[list[tuple[str, Path]], list[str]]:
    """Фолбэк: роль по имени файла. Несколько файлов на роль — первый по алфавиту."""
    warnings: list[str] = []
    chosen: dict[str, tuple[str, Path]] = {}
    unrecognized: list[str] = []
    for f in sorted(files, key=lambda p: p.name.lower()):
        if f.suffix.lower() not in CURSOR_EXTS:
            continue
        role = _role_for_stem(f.stem)
        if role is None:
            unrecognized.append(f.name)
            continue
        if role in chosen:
            warnings.append(
                f"для роли {role} несколько файлов: «{chosen[role][0]}» и «{f.name}» — применён первый"
            )
            continue
        chosen[role] = (f.name, f)
    if unrecognized:
        tail = "…" if len(unrecognized) > 8 else ""
        warnings.append(
            "имена файлов не распознаны (нужен .inf): " + ", ".join(unrecognized[:8]) + tail
        )
    ordered = [(role, chosen[role][1]) for role in CURSOR_ROLES if role in chosen]
    return (ordered, warnings)


def build(source_dir: Path, files: list[Path], item: CatalogItem) -> tuple[dict[str, Any], list[str]]:
    """Собрать схему курсоров из распакованного пакета."""
    warnings: list[str] = []
    entries: list[tuple[str, Path]] = []

    # Порядок предпочтения .inf: ближе к корню пакета (корневой Install.inf важнее
    # вариантов из подпапок вроде Optional\), затем с «cur»/«scheme» в имени, затем
    # обычный размер (Regular/Normal/Medium), а не Large/Extra-Large/XLarge.
    def _priority(inf: Path) -> tuple[int, int, int, str]:
        name_l = inf.name.lower()
        parent_l = inf.parent.name.lower()
        named = 0 if ("cur" in name_l or "scheme" in name_l) else 1
        sized = 0 if any(k in parent_l for k in ("regular", "normal", "default", "medium")) else 1
        return (_depth(inf, source_dir), named, sized, str(inf).lower())

    infs = sorted((f for f in files if f.suffix.lower() == ".inf"), key=_priority)
    used_inf: Path | None = None
    for inf in infs:
        sections = parse_inf(read_text_any(inf))
        files_by_name = _index_by_name(files, prefer_dir=inf.parent)
        for strategy in (_per_role_lines, _scheme_line, _inf_pairs):
            entries, found_warnings = strategy(sections, files_by_name)
            if entries:
                warnings.extend(found_warnings)
                used_inf = inf
                break
        if entries:
            break
    if used_inf is not None and len(infs) > 1:
        others = [str(p.relative_to(source_dir)) if p.is_relative_to(source_dir) else p.name
                  for p in infs if p != used_inf]
        tail = "…" if len(others) > 3 else ""
        warnings.append(
            f"в пакете несколько .inf — использован «{used_inf.name}»; "
            "другие варианты не применены: " + ", ".join(others[:3]) + tail
        )

    if not entries:
        entries, name_warnings = _name_entries(files)
        warnings.extend(name_warnings)

    if not entries:
        return ({}, warnings)

    present = {role for role, _ in entries}
    missing_roles = [r for r in CURSOR_ROLES if r not in present]
    if missing_roles:
        warnings.append(
            "роли не заданы (Windows оставит свои): " + ", ".join(missing_roles)
        )

    payload = {"name": item.title, "entries": [(role, str(path)) for role, path in entries]}
    return (payload, warnings)
