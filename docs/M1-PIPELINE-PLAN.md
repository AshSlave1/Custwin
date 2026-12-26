# M1 — конвейер применения пакетов

Цель: превратить витрину в рабочий инструмент. Сейчас карточка каталога не может
быть применена end-to-end: `src/ui/apply_dialog.py::_payload_for` отдаёт заглушки
(`entries: []`, hardcode `#0078D7`, `lnk: ""`), а `downloader.download` /
`safe_extract` / `validate_package_contents` не вызываются ниоткуда, кроме тестов.

Итог M1: карточка → скачивание → безопасная распаковка → валидация → разбор
конкретного пакета → реальный payload → ядро → снапшот/откат.

Sandbox-режим (запись в `HKCU\Software\Veneer\Sandbox`) — перенесён в M4:
он требует протаскивания `Target` через все applier'ы и логичнее вместе с
матрицей совместимости Win11.

## 1. Новый пакет `src/packages/`

    src/packages/__init__.py
    src/packages/errors.py       # PackageError(RuntimeError)
    src/packages/resolve.py      # resolve_item() + ResolvedPackage
    src/packages/formats/__init__.py
    src/packages/formats/cursors.py
    src/packages/formats/sounds.py
    src/packages/formats/themes.py
    src/packages/formats/icons.py
    src/packages/formats/wallpaper.py

### ResolvedPackage (dataclass, frozen)

    category: str
    title: str
    payload: dict[str, Any]     # готов к kernel.apply(category, **payload)
    files: list[Path]           # что реально применится (для отчёта в UI)
    warnings: list[str]         # «часть записей пропущена», «имя не распознано»
    source_dir: Path            # куда распаковано (для логов и отладки)

### resolve_item(item, *, transport, progress) -> ResolvedPackage

1. `item.download_url` пуст → `PackageError` (честный отказ, UI показывает текст).
2. Каталог назначения: `DOWNLOADS_DIR / <slug(item.title)>-<sha1(download_url)[:8]>`.
   Повторный вызов с тем же URL переиспользует уже распакованное (кеш).
3. Скачивание через `downloader.download` (httpx-клиент инжектится — тесты на
   `httpx.MockTransport`, сети в pytest нет).
4. Если `.zip` → `safe_extract` в каталог пакета. Иначе файл кладётся как есть
   (одиночный `.theme`, `.cur`-набор, картинка).
5. `validate_package_contents` по категории → отказ, если пусто/левое.
6. Диспетчеризация в `formats/<category>.build(source_dir, files, item)`.
7. Возврат `ResolvedPackage`; пустой `payload` = честная ошибка, не «успех».

## 2. Формат-парсеры (чистые функции, тестируются без сети)

Все парсеры: вход — список файлов + каталог, выход — `(payload, warnings)`.
Ни один не «угадывает успех»: нераспознанное идёт в `warnings`, а не в тишину.

### cursors.py
- Найти `.inf` в пакете. Разобрать INI (секции `[Scheme.Cur]` / `[Strings]` /
  строки `Role=path`), собрать пары роль→файл.
- Фолбэк: сопоставление по имени файла (`arrow.cur`→`Arrow`, `hand.cur`→`Hand`,
  `work.ani`→`AppStarting` и т.д.), таблица алиасов в модуле.
- Роли — строго из `CURSOR_ROLES` ядра (16 штук); всё остальное → `warnings`.
- Итог: `{"name": item.title, "entries": [(role, abs_path), ...]}`.
- Пустой `entries` → `PackageError` («в пакете не найдено ни одного курсора»).

### sounds.py
- Каждый `.wav` → событие из `SOUND_EVENTS` (14 имён) через нормализацию имени
  (`"Windows Start.wav"`, `"windows_start"`, `"start.wav"` → `SystemStart`).
- Таблица алиасов; нераспознанное → `warnings`, файл не применяется.
- Итог: `{"name": item.title, "entries": [(event, abs_path), ...]}`.

### themes.py
- Искать `.theme` (приоритет) → `{"path": <abs .theme>}`.
- Если есть только `.msstyles` → `payload={"path": ...}`, а признак `is_msstyles`
  выставляет оркестратор (совместимость это уже обрабатывает).
- Если `.theme` нет и нет `.msstyles` → `PackageError`.
- Вложенные каталоги: `.theme` может лежать на глубине — ищем рекурсивно.

### icons.py
- Найти `.ip` → payload `{"path": <abs .ip>}` для новой функции ядра
  `apply_icon_pack(path)` (см. п. 3).
- Если `.ip` нет, но есть `.ico` → честный отказ: применение одиночной `.ico`
  требует указания ярлыка, его в пакете нет.

### wallpaper.py
- Выбрать изображение: имя содержит `wallpaper`/`wall` → приоритет, иначе самый
  большой файл по размеру. Размеры читать из заголовка PNG/JPEG (без Pillow).
- Итог: `{"path": <abs>, "style": "fill"}`.

## 3. Правка ядра (Rust) — одна функция

`core/src/applier/icons.rs::apply_icon_pack` уже есть, но не экспортирован.

- `core/src/ffi.rs`: `#[pyfunction] fn apply_icon_pack(py, path: &str)` →
  `parse_icon_pack(text)` + `apply_icon_pack(base_dir, &entries)`.
- `register()`: добавить функцию.
- `src/core/kernel.py::apply`: ветка `icons` — если в payload есть `path` и это
  `.ip`, вызывать `apply_icon_pack`; старый путь `lnk`+`icon` оставить.
- Требует `maturin develop` после правки — пересборка `.pyd` в `.venv`.

## 4. Правка оболочки

### src/orchestrator/apply_flow.py
- `ApplyFlow` получает поле `resolver: Callable[[], ResolvedPackage] | None`.
- Новая стадия 0: «Подготовка пакета» (скачивание/распаковка) ДО проверки
  совместимости → потому что `is_msstyles` узнаётся только после распаковки.
- Прогресс: `0/4 подготовка → 1/4 совместимость → 2/4 применение → 3/4 журнал`.
- `inject_failure_at_step` остаётся, но сдвигается на +1 (тесты обновить).

### src/ui/apply_dialog.py
- `_payload_for` удалить. Вместо него `ApplyWorker` вызывает `resolve_item`.
- Отмену сделать честной: `threading.Event`-флаг, который `download` проверяет
  в `progress_cb` (в Rust-вызов отмена по-прежнему невозможна — это документируем
  в тексте кнопки: «Отмена доступна на этапе загрузки»).
- Показывать `warnings` из `ResolvedPackage` в диалоге после применения.

### src/ui/card.py / main_window
- Индикация «нет download_url» → кнопка «Применить» неактивна с подсказкой
  (сейчас проверка есть, сверить текст).

## 5. Тесты (pytest, без сети)

- `tests/python/test_pkg_cursors.py` — .inf с секциями + фолбэк по именам.
- `tests/python/test_pkg_sounds.py` — алиасы имён → события, нераспознанное в warnings.
- `tests/python/test_pkg_themes.py` — поиск `.theme` на глубине, отказ без него.
- `tests/python/test_pkg_icons.py` — `.ip` найден / `.ico` без ярлыка → отказ.
- `tests/python/test_pkg_wallpaper.py` — приоритет по имени, иначе по размеру.
- `tests/python/test_resolve.py` — `httpx.MockTransport`: zip-пакет курсоров
  end-to-end → payload с реальными путями; повторный resolve берёт кеш.
- Фикстуры в `tests/python/fixtures/packages/` (собираются в тесте через `zipfile`).

Цель: +25–30 тестов, `pytest` остаётся зелёным, `ruff`/`mypy` чисты.

## 6. Порядок работ (по одному модулю, с коммитом после каждого)

1. `packages/errors.py` + `resolve.py` каркас + `test_resolve` на MockTransport.
2. `formats/wallpaper.py` — самый простой, обкатать схему.
3. `formats/themes.py`.
4. `formats/cursors.py` (самый объёмный: INI + алиасы).
5. `formats/sounds.py`.
6. `formats/icons.py` + Rust `apply_icon_pack` + `kernel.apply` + пересборка.
7. `apply_flow.resolve` стадия + обновление `test_orchestrator`.
8. `apply_dialog` — убрать `_payload_for`, warnings, честная отмена.
9. Прогон: `pytest`, `ruff`, `mypy --explicit-package-bases`, `cargo test`.
10. Живой прогон на реальном GitHub-пакете (Win10 22H2) + скриншот.

### Итог шага 10 (живой прогон, 26.12.2026)

Прогон через `resolve_item` на двух реальных релизах GitHub (не через карточки
каталога — там пока README-ссылки, см. M2), кеш в
`%LOCALAPPDATA%\Veneer\downloads`:

| Пакет | Файлов | Ролей | Предупреждения |
|---|---|---|---|
| ful1e5/BreezeX_Cursor v2.0.1 (`.zip`, 3 варианта размера) | 69 | 13 из 16 | выбран `BreezeX-Dark-Regular-Windows\install.inf` (не Extra-Large/Large); не заданы No, SizeNWSE, SizeNESW |
| makipom/BlueArchive-Cursors (`.zip`, корневой `Install.inf` + 10 в `Optional\`) | 33 | 15 из 16 | выбран корневой `Install.inf`; не задан Person (в схеме 15 путей) |

Найденные и исправленные на живых пакетах баги парсера курсоров:
- `_scheme_line` резал по запятой всю строку реестра (включая `HKCU,…,"%SCHEME_NAME%",,`)
  → сдвиг ролей; теперь берётся только поле значения, позиция = роль от Arrow,
  короткий список (15 без Person) допустим, длиннее 16 (clickgen/KDE) — пропуск.
- `.inf` выбирался по имени → варианты из `Optional\` и папки Extra-Large
  побеждали; теперь выбор: глубина от корня → «cur»/«scheme» в имени → Regular/
  Normal/Medium → путь; файлы ищутся сначала в папке выбранного `.inf`.
- При нескольких `.inf` в пакете — предупреждение, какой использован и какие
  варианты не применены.

Ядро в живом прогоне не вызывалось — системное состояние не менялось.
Живое применение через `ApplyFlow` (снапшот → HKCU → broadcast) решено не делать
до M2: после него появятся карточки с настоящими `download_url`, и прогон можно
будет сделать прямо из UI вместе со скриншотом.

## 7. Вне M1 (не делать сейчас)

- Sandbox-режим, dry-run, матрица Win11 → M4.
- Токены/каналы краулеров, `extract_package_links` → M2.
- Упаковка в exe, инсталлятор → M5.

## 8. Известные ограничения, которые НЕ прячем

- Rust-вызов не прерывается: отмена работает только до входа в ядро.
- Сторонний `.msstyles` применяется только через хук темы (`native/`, форк
  SecureUxTheme 4.0.0): его установка требует прав администратора и перезагрузки,
  а на Win11 и при несовместимой сборке `.msstyles` — честный отказ, а не
  тихое «применилось» (`docs/THEMES.md`).
- Пакеты без внятных имён файлов (курсоры «1.cur, 2.cur») требуют `.inf`;
  без него — отказ с текстом, а не догадки.
